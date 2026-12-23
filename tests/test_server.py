"""Explorer (server.py) with stubs for the run config, the passes and the browser: start_run, record_agent, close,
and how their errors reach the agent.
"""

import asyncio
import contextlib
import dataclasses
import functools
import json
import time
from types import SimpleNamespace

import anyio
import pytest

from certinia_i18n_explorer import server as server_module, sf_auth, sf_rest
from certinia_i18n_explorer.browser import Org, SetupError
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.sf_lang import LanguageSwitcher, Pair
from sfcli import LOGIN_ACCESS
from helpers import run_outputs, text_of, write_usecase
from sfdoubles import (A2, FAKE_TOKEN, FRONTDOOR_SECRET, FRONTDOOR_URL, INSTANCE, MANAGER, ROLE, SINGLEACCESS,
                       FakeBrowser, PsaOrg, call_ok, connector, make_session, passes, result_text, run, timecard)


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


@pytest.mark.parametrize("ends", ["the run is closed", "the start fails"])
def test_a_browser_that_does_not_close_hides_no_failed_restore(tmp_path, monkeypatch, ends):
    org = PsaOrg(language="de", locale="de_DE")

    class Stuck(FakeBrowser):
        async def open_org(self):
            org.fail_update = lambda values: "de_DE" in values
            if ends == "the start fails":
                raise SetupError("cannot open the page")
            return await super().open_org()

        async def close(self):
            raise OSError("the browser does not close")

    explorer = stub_explorer(monkeypatch, tmp_path, org, Stuck)

    async def scenario():
        if ends == "the run is closed":
            assert not (await explorer.start_run("--usecase UC-01 --lang fr:fr_CA")).is_error
        with pytest.raises(OSError, match="the browser does not close"):
            await (explorer.close() if explorer.session else explorer.start_run("--usecase UC-01 --lang fr:fr_CA"))
        return await explorer.start_run("--usecase UC-01 --lang fr:fr_CA")

    assert text_of(run(scenario())).startswith("error: could not restore staff to de:de_DE")


def test_a_blocked_start_closes_the_session_and_restores(tmp_path, monkeypatch):
    """A SetupError at the start (here: a blocked week) is an error result, with the language untouched."""
    org = PsaOrg([timecard("a0X000000000001", "Draft")], language="de", locale="de_DE")
    result = run(stub_explorer(monkeypatch, tmp_path, org).start_run("--usecase UC-01 --lang fr:fr_CA"))
    assert result.is_error and "does not handle" in result.content[0].text
    assert org.pair == Pair("de", "de_DE") and org.writes == []


# --- after a restore that failed: when a run with --lang may start again ---------------------------------------

LANG_RUN = "--usecase UC-01 --lang fr:fr_CA"


def run_that_is_not_put_back(monkeypatch, tmp_path, data=True, ends=("finish",)):
    """A run whose language restore failed, `ends` being the calls that tried it; then the org works again."""
    if data:
        monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    org = PsaOrg(language="de", locale="de_DE")
    explorer = stub_explorer(monkeypatch, tmp_path, org)
    assert not run(explorer.start_run(LANG_RUN)).is_error
    org.fail_update = lambda values: "de_DE" in values
    for name in ends:
        run(explorer.call(name, {"summary": "s", "skipped_steps": [], "deleted_rows": []} if name == "finish" else {}))
    org.fail_update = None
    assert org.pair == Pair("en_US", "en_CA")
    return explorer, org


def start_again(explorer):
    async def scenario():
        started = await explorer.start_run(LANG_RUN)
        await explorer.close()
        return text_of(started)

    return run(scenario())


def test_a_later_restore_of_the_same_run_allows_the_next_one(tmp_path, monkeypatch):
    explorer, org = run_that_is_not_put_back(monkeypatch, tmp_path, data=False, ends=("record_agent",))
    assert "could not restore staff to de:de_DE" in explorer.unrestored
    assert start_again(explorer).startswith("run started")  # its close of the old run put the language back
    assert org.pair == Pair("de", "de_DE") and explorer.unrestored is None


def test_the_late_end_of_an_earlier_run_does_not_end_the_refusal(tmp_path, monkeypatch):
    """The first run's record_agent goes on only after the second run could not be put back."""
    org = PsaOrg(language="de", locale="de_DE")
    explorer = stub_explorer(monkeypatch, tmp_path, org)

    async def scenario():
        await explorer.start_run(LANG_RUN)
        first, held, go = explorer.session, asyncio.Event(), asyncio.Event()
        end_passes = first.end_passes

        async def late():
            held.set()
            await go.wait()
            await end_passes()

        first.end_passes = late
        recorded = asyncio.create_task(explorer.record_agent({}))
        await held.wait()
        await explorer.start_run(LANG_RUN)  # closes the first run: its language is back
        org.fail_update = lambda values: "de_DE" in values
        await explorer.close()
        go.set()
        await recorded
        return first.passes.restored, text_of(await explorer.start_run(LANG_RUN))

    restored, refused = run(scenario())
    assert restored and refused.startswith("error: could not restore staff to de:de_DE")


@pytest.mark.parametrize("ends", [("finish",), ("finish", "record_agent")])
def test_the_language_put_back_by_the_setup_allows_the_next_run(tmp_path, monkeypatch, ends):
    explorer, org = run_that_is_not_put_back(monkeypatch, tmp_path, ends=ends)
    LanguageSwitcher(ROLE, connector(org)(ROLE)).restore_pending()  # what /i18n-setup runs
    assert org.pair == Pair("de", "de_DE")
    assert start_again(explorer).startswith("run started") and org.pair == Pair("de", "de_DE")


def test_a_finish_whose_browser_does_not_close_still_allows_the_next_run_after_the_setup(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    org = PsaOrg(language="de", locale="de_DE")
    explorer = stub_explorer(monkeypatch, tmp_path, org)

    async def stuck():
        raise OSError("the browser does not close")

    async def scenario():
        await explorer.start_run(LANG_RUN)
        explorer.session.browser.close = stuck
        org.fail_update = lambda values: "de_DE" in values
        with pytest.raises(OSError, match="the browser does not close"):
            await explorer.call("finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []})

    run(scenario())
    org.fail_update = None
    LanguageSwitcher(ROLE, connector(org)(ROLE)).restore_pending()  # what /i18n-setup runs
    assert start_again(explorer).startswith("run started") and org.pair == Pair("de", "de_DE")


@pytest.mark.parametrize("state", ["note there", "note unreadable", "a folder in its place", "note not accessible",
                                   "notes folder gone", "no note ever written", "a data folder only later"])
def test_a_language_that_may_not_be_back_refuses_the_next_run(tmp_path, monkeypatch, state):
    explorer, org = run_that_is_not_put_back(monkeypatch, tmp_path, data=state not in ("no note ever written", "a data folder only later"))
    if state == "a data folder only later":
        monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
        sf_auth.write_pending(MANAGER.username, "de:de_DE", "fr:fr_CA")  # the folder of the notes is there
    note = sf_auth.pending_file(ROLE.username)
    if state == "note unreadable":
        note.write_text("{", encoding="utf-8")
    elif state == "a folder in its place":
        note.unlink()
        note.mkdir()
    elif state == "note not accessible":
        def denied(path):
            raise PermissionError(f"access denied: {path}")

        monkeypatch.setattr(type(note), "lstat", denied)
    elif state == "notes folder gone":
        note.unlink()
        note.parent.rmdir()
    writes = len(org.writes)
    for _ in range(2):  # the first refusal does not end it
        assert start_again(explorer).startswith("error: could not restore staff to de:de_DE")
    assert len(org.writes) == writes


def test_a_start_that_fails_and_is_not_put_back_refuses_the_next_run(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")

    class Broken(FakeBrowser):
        async def open_org(self):
            org.fail_update = lambda values: "de_DE" in values
            raise SetupError("cannot open the page")

    explorer = stub_explorer(monkeypatch, tmp_path, org, Broken)
    assert "cannot open the page" in start_again(explorer)
    assert start_again(explorer).startswith("error: could not restore staff to de:de_DE")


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


def write_run_config(folder, instance_url, roles="staff: {username: staff@example.com.test}"):
    (folder / "config").mkdir()
    (folder / "config" / "run.yaml").write_text(
        f"instance_url: '{instance_url}'\nroles: {{{roles}}}\n", encoding="utf-8")


@pytest.mark.parametrize("name, last", [("staff", False), ("consultant", True)])
def test_a_run_is_built_from_the_config_and_the_arguments(tmp_path, monkeypatch, name, last):
    """The real salesforce() and passes_for(): only the sf CLI, the REST transport and the browser are fakes."""
    org = PsaOrg([timecard(A2, "Submitted")], language="de", locale="de_DE")
    role = dataclasses.replace(ROLE, name=name)
    order = (MANAGER, role) if last else (role, MANAGER)
    write_run_config(tmp_path, INSTANCE, ", ".join(f"{r.name}: {{alias: {r.alias}, username: {r.username}}}" for r in order))
    write_usecase(tmp_path, name)
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(sf_auth, "make_runner", lambda *a, **kw: org.sf)
    monkeypatch.setattr(sf_rest, "Connector", functools.partial(sf_rest.Connector, transport=org.http))
    made = {}

    def browser(**kw):
        made.update(kw)
        return FakeBrowser(org, opener=kw["opener"])

    monkeypatch.setattr(server_module, "BrowserSession", browser)

    async def scenario():
        explorer = Explorer()
        started = await explorer.start_run("--usecase UC-01 --lang fr:fr_CA --max-tool-calls 7 --headed --viewport 1366x768")
        session = explorer.session
        await explorer.close()
        return text_of(started), session

    text, session = run(scenario())
    assert "Budget: 7 tool calls" in text and "of them 1 rejected first" in text  # the Reject needs the manager's role
    assert (made["headless"], made["viewport"]) == (False, (1366, 768))
    assert made["org"] == Org.from_instance_url(INSTANCE)  # the org lock
    assert session.info.role == session.passes.role.name == name
    assert {c[0] for c in org.calls if "FROM pse__Timecard_Header__c" in str(c[3])} == {ROLE.alias}  # whose week
    assert [c[0] for c in org.calls if c[2] == SINGLEACCESS] == [ROLE.alias]  # who opens the browser
    assert session.prefetch_roles == (role, MANAGER)


def test_a_run_config_error_never_shows_a_token(tmp_path, monkeypatch):
    """The config's own words come back to the agent: an instance_url pasted with a login link and a token."""
    write_run_config(tmp_path, f"https://x.sandbox.my.salesforce.com/secur/frontdoor.jsp?otp=OTPSECRET {LOGIN_ACCESS}")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    write_usecase(tmp_path)
    result = run(Explorer().start_run("--usecase UC-01"))
    text = result.content[0].text
    assert result.is_error and "not a sandbox URL" in text and "[redacted]" in text
    assert LOGIN_ACCESS not in text and "OTPSECRET" not in text


def test_a_use_case_error_leaves_no_part_of_a_token(tmp_path, monkeypatch):
    """The error shows the first 80 characters of a line: here a token is across that cut."""
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    write_usecase(tmp_path)
    (tmp_path / "usecases" / "UC-01.md").write_text("x" * 65 + LOGIN_ACCESS + "\n", encoding="utf-8")
    text = text_of(run(Explorer().start_run("--usecase UC-01")))
    assert "its first line is now `xxx" in text and LOGIN_ACCESS[:12] not in text


def test_an_argument_error_never_shows_a_login_link():
    text = text_of(run(Explorer().start_run(FRONTDOOR_URL)))
    assert "unexpected argument" in text and "[redacted]" in text and FRONTDOOR_SECRET not in text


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


def test_the_server_that_ends_restores_the_language(tmp_path, monkeypatch):
    """Claude Code closes the server in the middle of pass 2: neither finish nor record_agent was called."""
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    explorer = Explorer()

    async def run_until_the_client_leaves(*args):
        explorer.session = session
        await session.start("x")
        await session.call("next_pass", {})
        assert org.pair == Pair("fr", "fr_CA")

    monkeypatch.setattr(server_module, "Explorer", lambda: explorer)
    monkeypatch.setattr(server_module, "stdio_server", lambda: contextlib.nullcontext((None, None)))
    monkeypatch.setattr(server_module, "build_server", lambda e: SimpleNamespace(
        run=run_until_the_client_leaves, create_initialization_options=lambda: None))
    anyio.run(server_module._serve)
    assert org.pair == Pair("de", "de_DE") and session.closed


def test_a_cancelled_start_still_restores_the_language(tmp_path, monkeypatch):
    """The client cancels start_run after the switch: every await of the way out would be cancelled again."""
    org = PsaOrg(language="de", locale="de_DE")
    scopes = []

    class Cancelling(FakeBrowser):
        async def open_org(self):
            assert org.pair == Pair("en_US", "en_CA")  # switched: something to put back
            scopes[0].cancel()
            await anyio.sleep(0)

    explorer = stub_explorer(monkeypatch, tmp_path, org, Cancelling)

    async def scenario():
        with anyio.CancelScope() as scope:
            scopes.append(scope)
            await explorer.start_run("--usecase UC-01 --lang fr:fr_CA")
        return scope.cancelled_caught

    assert run(scenario()) and org.pair == Pair("de", "de_DE")


def test_two_starts_at_once_leave_one_run_open(tmp_path, monkeypatch):
    browsers = []

    class Kept(FakeBrowser):
        def __init__(self, org):
            super().__init__(org)
            browsers.append(self)

        async def start(self):
            await asyncio.sleep(0)  # the other start gets its turn here

    explorer = stub_explorer(monkeypatch, tmp_path, PsaOrg(), Kept)

    async def scenario():
        await asyncio.gather(*(explorer.start_run("--usecase UC-01") for _ in range(2)))
        return [b.closed for b in browsers]

    assert run(scenario()) == [True, False]  # the second start closed the first run


def test_bad_arguments_and_an_unknown_tool_are_error_results():
    bad = run(Explorer().start_run("--usecase UC-01 --bogus"))
    assert bad.is_error and "unknown option --bogus" in bad.content[0].text
    unknown = run(Explorer().call("nope", {}))
    assert unknown.is_error and "unknown tool nope" in unknown.content[0].text
