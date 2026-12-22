"""Explorer (server.py) with stubs for the run config, the passes and the browser: start_run, record_agent, close,
and how their errors reach the agent.
"""

import json
import time

import pytest

from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import Org, SetupError
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.sf_lang import Pair
from sfcli import LOGIN_ACCESS
from helpers import run_outputs, write_usecase
from sfdoubles import (FAKE_TOKEN, MANAGER, ROLE, FakeBrowser, PsaOrg, call_ok, connector, make_session,
                       passes, result_text, run, timecard)


def stub_explorer(monkeypatch, tmp_path, org, browser=FakeBrowser, connect=None):
    """An Explorer whose start_run builds its run from the fake org: the run config, the passes (a run with
    --lang) and the browser (`browser`, a FakeBrowser class) are stubs; the runs go to tmp_path. `connect`: the
    run's token connector (default: none, the passes make their own)."""
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    write_usecase(tmp_path)
    roles = (connect, (ROLE, MANAGER), ROLE, (ROLE, MANAGER)) if connect else ()
    monkeypatch.setattr(server_module, "salesforce", lambda opts: server_module.SalesforceRun(
        "https://example.my.salesforce.com/lightning/page/home",
        Org.from_instance_url("https://example.my.salesforce.com"), lambda: "", *roles))
    monkeypatch.setattr(server_module, "passes_for",
                        lambda opts, sf: passes(org, opts.lang, connect=connect) if opts.lang else None)
    monkeypatch.setattr(server_module, "BrowserSession", lambda *a, **kw: browser(org))
    return Explorer()


def test_a_failed_restore_reaches_the_agent_and_blocks_the_next_run(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    org.fail_update = lambda values: True
    result = result_text(run(session.call("finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []})))
    assert "could not restore" in result and "/i18n-setup" in result
    explorer = Explorer()
    explorer.session = session
    run(explorer.close())
    assert explorer.unrestored and "de:de_DE" in explorer.unrestored
    monkeypatch.setattr(server_module, "salesforce",
                        lambda opts: server_module.SalesforceRun("https://x.my.salesforce.com/", None, None))
    monkeypatch.setattr(server_module, "passes_for", lambda opts, sf: None)
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    write_usecase(tmp_path)
    refused = run(explorer.start_run("--usecase UC-01 --lang fr:fr_CA"))
    assert refused.is_error and "could not restore" in refused.content[0].text


def test_a_blocked_start_closes_the_session_and_restores(tmp_path, monkeypatch):
    """A SetupError at the start (here: a blocked week) is an error result, with the language untouched."""
    org = PsaOrg([timecard("a0X000000000001", "Draft")], language="de", locale="de_DE")
    result = run(stub_explorer(monkeypatch, tmp_path, org).start_run("--usecase UC-01 --lang fr:fr_CA"))
    assert result.is_error and "does not handle" in result.content[0].text
    assert org.pair == Pair("de", "de_DE") and org.writes == []


@pytest.mark.parametrize("arguments", [{}, {"agent_type": "certinia-i18n-explorer:explorer",
                                            "agent_transcript_path": "does-not-exist.jsonl"}])
def test_record_agent_restores_the_language_whatever_it_can_read(tmp_path, arguments):
    """The agent stopped without finish: the hook's call is the only signal, even when nothing can be recorded."""
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    call_ok(session, "next_pass", {})
    assert org.pair == Pair("fr", "fr_CA")
    explorer = Explorer()
    explorer.session = session
    run(explorer.record_agent(arguments))
    assert org.pair == Pair("de", "de_DE")
    document = run_outputs(tmp_path / "run").document
    assert document["run"]["language_restored"] is True


def test_a_start_error_never_shows_an_api_token(tmp_path, monkeypatch):
    """A SetupError after the token was fetched (here: the page cannot be opened) reaches start_run's result
    redacted, whatever words it carries."""
    org = PsaOrg(language="de", locale="de_DE")

    class Stub(FakeBrowser):
        async def open_org(self):
            raise SetupError(f"cannot open the page: {FAKE_TOKEN} twice: {FAKE_TOKEN}")

    explorer = stub_explorer(monkeypatch, tmp_path, org, Stub)
    result = run(explorer.start_run("--usecase UC-01 --lang fr:fr_CA"))
    text = result.content[0].text
    assert result.is_error and "cannot open the page" in text and "00DFAKE!" not in text
    assert org.pair == Pair("de", "de_DE")


def test_a_failed_browser_start_joins_the_token_prefetch_and_restores(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    connect = connector(org)
    started = []
    real_prefetch = connect.prefetch

    def slow_prefetch(roles):
        real_prefetch(roles)
        time.sleep(0.2)  # still running when the browser start fails
        started.append("tokens")

    connect.prefetch = slow_prefetch

    class Stub(FakeBrowser):
        async def start(self):
            raise SetupError("Chromium is not installed")

    explorer = stub_explorer(monkeypatch, tmp_path, org, Stub, connect)

    async def scenario():  # checked inside the loop: asyncio.run's executor shutdown would join the thread anyway
        result = await explorer.start_run("--usecase UC-01 --lang fr:fr_CA")
        return result, list(started)

    result, seen = run(scenario())
    assert result.is_error and "Chromium is not installed" in result.content[0].text
    assert seen == ["tokens"]  # the thread was joined before the error came out
    assert org.token_fetches == {"ts-staff": 1, "ts-manager": 1} and org.pair == Pair("de", "de_DE")


def test_a_missing_sf_cli_is_run_not_started_with_the_install_command(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "run.yaml").write_text(
        "instance_url: https://example--test.sandbox.my.salesforce.com\n"
        "roles: {staff: {username: staff@example.com.test}}\n", encoding="utf-8")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    explorer = Explorer()
    write_usecase(tmp_path)
    result = run(explorer.start_run("--usecase UC-01"))
    assert result.is_error and "/i18n-setup" in result.content[0].text
    assert str(tmp_path / "data") in result.content[0].text and explorer.session is None


def test_a_use_case_role_not_in_the_config_names_the_file_and_the_roles(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "run.yaml").write_text(
        "instance_url: https://example--test.sandbox.my.salesforce.com\n"
        "roles: {staff: {username: staff@example.com.test}, manager: {username: manager@example.com.test}}\n",
        encoding="utf-8")
    (tmp_path / "usecases").mkdir()
    (tmp_path / "usecases" / "UC-01.md").write_text("---\nrole: Staff\n---\n# UC-01 Title\n\nDo it.\n", encoding="utf-8")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    result = run(Explorer().start_run("--usecase UC-01"))
    text = result.content[0].text
    assert result.is_error and text.startswith(f"error: {tmp_path / 'usecases' / 'UC-01.md'}: the role `Staff` is not "
                                               "in config/run.yaml, whose roles are staff, manager. Change the line "
                                               "`role: Staff` to one of them, for example `role: staff`.\nUsage: ")


def test_a_next_pass_after_record_agent_is_restored_when_the_run_closes(tmp_path):
    """record_agent restores at once but leaves the session open (a resumed agent may call again): a later
    next_pass switches the user to the target, and the close must put the language back once more."""
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    explorer = Explorer()
    explorer.session = session
    run(explorer.record_agent({}))
    assert org.pair == Pair("de", "de_DE")
    call_ok(session, "next_pass", {})
    assert org.pair == Pair("fr", "fr_CA")
    run(explorer.close())
    assert org.pair == Pair("de", "de_DE") and explorer.unrestored is None
    assert run_outputs(tmp_path / "run").document["run"]["language_restored"] is True


def write_run_config(folder, instance_url):
    (folder / "config").mkdir()
    (folder / "config" / "run.yaml").write_text(
        f"instance_url: '{instance_url}'\nroles: {{staff: {{username: staff@example.com.test}}}}\n", encoding="utf-8")


def test_a_run_config_error_never_shows_a_token(tmp_path, monkeypatch):
    """The config's own words come back to the agent: an instance_url pasted with a login link and a token."""
    write_run_config(tmp_path, f"https://x.sandbox.my.salesforce.com/secur/frontdoor.jsp?otp=OTPSECRET {LOGIN_ACCESS}")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    write_usecase(tmp_path)
    result = run(Explorer().start_run("--usecase UC-01"))
    text = result.content[0].text
    assert result.is_error and "not a sandbox URL" in text and "[redacted]" in text
    assert LOGIN_ACCESS not in text and "OTPSECRET" not in text


def test_a_record_agent_error_never_shows_a_token(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    explorer = Explorer()
    explorer.session = session

    def broken(*args):
        raise RuntimeError(f"cannot read the transcript: {FAKE_TOKEN} {LOGIN_ACCESS}")

    monkeypatch.setattr(server_module.observe, "observe", broken)
    result = run(explorer.record_agent({}))
    text = result.content[0].text
    assert result.is_error and "cannot read the transcript" in text
    assert FAKE_TOKEN not in text and LOGIN_ACCESS not in text and org.pair == Pair("de", "de_DE")


def test_a_second_start_run_restores_the_language_of_the_run_it_replaces(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    explorer = stub_explorer(monkeypatch, tmp_path, org)

    async def scenario():
        first = await explorer.start_run("--usecase UC-01 --lang fr:fr_CA")
        assert not first.is_error, first.content[0].text
        await explorer.call("next_pass", {})
        assert org.pair == Pair("fr", "fr_CA")
        second = await explorer.start_run("--usecase UC-01")
        await explorer.close()
        return second

    second = run(scenario())
    assert not second.is_error and org.pair == Pair("de", "de_DE")
    assert "Use case UC-01: Title (role staff)" in second.content[0].text  # the parsed use case reaches the run
    documents = [json.loads(p.read_text("utf-8")) for p in tmp_path.glob("i18n-explorer-runs/*/findings.json")]
    assert [d["run"]["usecase"] for d in documents] == [{"id": "UC-01", "title": "Title"}] * 2


def test_a_start_that_fails_with_an_unexpected_error_restores_and_lets_it_through(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")

    class Crashing(FakeBrowser):
        async def state(self):  # after the switch to the baseline: the language check
            raise RuntimeError("the page crashed")

    explorer = stub_explorer(monkeypatch, tmp_path, org, Crashing)
    with pytest.raises(RuntimeError, match="the page crashed"):
        run(explorer.start_run("--usecase UC-01 --lang fr:fr_CA"))
    assert org.updates and org.pair == Pair("de", "de_DE") and explorer.session is None


def test_bad_arguments_and_an_unknown_tool_are_error_results():
    bad = run(Explorer().start_run("--usecase UC-01 --bogus"))
    assert bad.is_error and "unknown option --bogus" in bad.content[0].text
    unknown = run(Explorer().call("nope", {}))
    assert unknown.is_error and "unknown tool nope" in unknown.content[0].text
