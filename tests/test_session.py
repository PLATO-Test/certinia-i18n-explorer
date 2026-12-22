"""A run with --lang through Session, with the fake org and a stub browser: the tools of both passes, the outputs,
the API tokens and the login link, and every way out of a run that must restore the language.
"""

import asyncio
import json
import threading
from types import SimpleNamespace

import pytest

from certinia_i18n_explorer import coverage
from certinia_i18n_explorer.browser import SetupError, ToolError
from certinia_i18n_explorer.report_md import render
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.sf_rest import RestError
from helpers import assert_no_secrets, isolated_environment, run_outputs
from sfdoubles import (A1, A2, A3, A4, A5, FAKE_TOKEN, FRONTDOOR_SECRET, FRONTDOOR_URL, MANAGER_TOKEN, ROLE,
                       SINGLEACCESS, WORKITEM, FakePage, finding, PsaOrg, call_ok, make_session, result_text, run, timecard)


# --- the session: the tools and every way out -----------------------------------------------------

@pytest.fixture(scope="module")
def two_pass_run(tmp_path_factory):
    """One whole run with two passes, shared by the tests below: start (the week holds a Saved and a Submitted
    timecard), a checkpoint, next_pass, the same checkpoint and a new one, a second next_pass, a finding, a
    refused finding, finish. The page shows a login link and the finding quotes it (outputs must hide it)."""
    folder = tmp_path_factory.mktemp("two-passes")
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], language="de", locale="de_DE")
    session = make_session(folder, org)
    reported = finding(description=f"d {FRONTDOOR_URL} {FRONTDOOR_SECRET}", checkpoint="timecard-empty")

    async def scenario():
        r = {"start": await session.start("--usecase UC-01 --lang fr:fr_CA")}
        r["first"] = await session.call("checkpoint", {"name": "timecard-empty"})
        r["next"] = await session.call("next_pass", {})
        r["reference"] = await session.call("checkpoint", {"name": "timecard-empty"})
        r["no_reference"] = await session.call("checkpoint", {"name": "only-in-two"})
        r["next_again"] = await session.call("next_pass", {})
        r["finding"] = await session.call("report_finding", reported)
        r["bad_finding"] = await session.call("report_finding", dict(reported, checkpoint="nope"))
        r["finish"] = await session.call("finish", {  # the Reject's token
            "summary": f"done {MANAGER_TOKEN}", "skipped_steps": [], "deleted_rows": []})
        return r

    with isolated_environment(folder):  # a module fixture runs before conftest.py's autouse one
        results = run(scenario())
    assert org.unexpected == []  # (the autouse check in conftest.py does not cover a module fixture)
    run_dir = session.run_dir
    return SimpleNamespace(
        org=org, session=session, run_dir=run_dir, results={k: v if isinstance(v, str) else result_text(v)
                                                            for k, v in results.items()},
        errors={k for k, v in results.items() if isinstance(v, dict) and v.get("is_error")},
        events=run_outputs(run_dir).events, document=run_outputs(run_dir).document)


def test_two_passes_no_step_is_an_error(two_pass_run):
    assert two_pass_run.errors == set(), two_pass_run.results


def test_two_passes_the_results_name_the_pass_and_the_references(two_pass_run):
    r = two_pass_run.results
    assert "pass 1 of 2 · language en_US:en_CA" in r["start"] and "2 timecards deleted (of them 1 rejected first)" in r["start"]
    assert "pass 1 of 2 (en_US:en_CA)" in r["first"] and "reference" not in r["first"]
    assert "pass 2 of 2" in r["next"] and "fr:fr_CA" in r["next"] and "checkpoints of pass 1: timecard-empty" in r["next"]
    assert "no reference: pass 1 has no checkpoint named only-in-two" in r["no_reference"]  # the texts: below
    assert "already called" in r["next_again"]


def test_two_passes_a_fresh_login_and_the_browser_locale_per_pass(two_pass_run):
    browser = two_pass_run.session.browser
    assert browser.opened == 2  # a fresh frontdoor URL for each pass
    assert browser.locales == ["en-US", "fr-CA"]  # Accept-Language: the baseline, then the target


def test_two_passes_checkpoints_keep_a_screenshot_and_the_text(two_pass_run):
    run_dir = two_pass_run.run_dir
    assert (run_dir / "screenshots" / "checkpoint-p1-timecard-empty.png").is_file()
    text = (run_dir / "checkpoints" / "p2-timecard-empty.txt").read_text("utf-8")
    assert text.startswith(FakePage.url + "\n\npage text in fr") and "frontdoor.jsp?[redacted]" in text


def test_two_passes_the_trajectory_says_which_pass_each_action_belongs_to(two_pass_run):
    events = two_pass_run.events
    assert [(e["tool"], e["pass"], e["pass_lang"]) for e in events if e["tool"] in ("start_run", "checkpoint", "next_pass")] \
        == [("start_run", 1, "en_US:en_CA"), ("checkpoint", 1, "en_US:en_CA"), ("next_pass", 2, "fr:fr_CA"),
            ("checkpoint", 2, "fr:fr_CA"), ("checkpoint", 2, "fr:fr_CA"), ("next_pass", 2, "fr:fr_CA")]
    assert [(e["tool"], e["browser_locale"]) for e in events if e["tool"] in ("start_run", "next_pass")] \
        == [("start_run", "en-US"), ("next_pass", "fr-CA"), ("next_pass", "fr-CA")]
    assert events[0]["cleanup"] == {"pass": 1, "deleted": [A1, A2], "rejected": [A2], "adjusted": [], "canceled": []}
    assert all(isinstance(e["elapsed_s"], float) for e in events)  # start_run too


def test_two_passes_a_finding_names_a_checkpoint_of_its_pass(two_pass_run):
    r = two_pass_run.results
    assert "recorded (finding 1)" in r["finding"]
    assert "not a checkpoint of this pass" in r["bad_finding"] and "timecard-empty" in r["bad_finding"]
    (f,) = two_pass_run.document["findings"]
    assert (f["pass"], f["pass_lang"], f["checkpoint"]) == (2, "fr:fr_CA", "timecard-empty")


def test_two_passes_finish_restores_the_language(two_pass_run):
    assert "language restored to de:de_DE" in two_pass_run.results["finish"]
    assert two_pass_run.org.pair == Pair("de", "de_DE")
    run_ = two_pass_run.document["run"]
    assert (run_["status"], run_["language_original"], run_["language_restored"]) == ("completed", "de:de_DE", True)


def test_two_passes_findings_json_records_the_passes(two_pass_run):
    passes_ = two_pass_run.document["run"]["passes"]
    assert [(p["pass"], p["pass_lang"], p["browser_locale"], p["checkpoints"]) for p in passes_] == [
        (1, "en_US:en_CA", "en-US", ["timecard-empty"]), (2, "fr:fr_CA", "fr-CA", ["timecard-empty", "only-in-two"])]
    assert (passes_[0]["deleted_timecards"], passes_[0]["rejected_timecards"]) == ([A1, A2], [A2])


def test_two_passes_report_md_is_the_outputs_rendered(two_pass_run):
    assert_report_is_rendered_from_the_outputs(two_pass_run.run_dir)


def test_two_passes_no_output_holds_a_token(two_pass_run):
    assert two_pass_run.org.rejects == [WORKITEM]  # the Reject ran, with the manager's token
    assert_no_secrets(two_pass_run.run_dir, SECRETS,
                      written=("findings.json", "report.md", "trajectory.jsonl", "p1-timecard-empty.txt"))


def assert_report_is_rendered_from_the_outputs(run_dir):
    """report.md is findings.json and the trajectory's coverage, rendered (the renderer: test_report_md.py)."""
    document = run_outputs(run_dir).document
    events = run_outputs(run_dir).events
    expected = render(document, coverage.build(events))
    assert (run_dir / "report.md").read_text("utf-8") == expected


# the API tokens (staff's, the manager's, the refreshed ones), the Aura token and the login link's one-time token
SECRETS = (FAKE_TOKEN, MANAGER_TOKEN, "00DFAKE!", "SECRET-TOKEN", FRONTDOOR_SECRET, "frontdoor.jsp?otp")


def test_an_expired_token_is_refreshed_once_and_the_run_goes_on(tmp_path):
    org = PsaOrg([timecard(A1)], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    call_ok(session, "checkpoint", {"name": "timecard-empty"})
    org.expire("ts-staff")  # between the two passes
    org.timecards.append(timecard(A2))
    call_ok(session, "next_pass", {})
    assert org.token_fetches == {"ts-staff": 2, "ts-manager": 1} and org.deleted == [A1, A2] and org.pair == Pair("fr", "fr_CA")
    refreshed = f"{FAKE_TOKEN}-2"
    assert set(session.passes.secrets()) == {FAKE_TOKEN, MANAGER_TOKEN, refreshed}
    call_ok(session, "checkpoint", {"name": "timecard-empty"})  # the page shows the refreshed token
    assert refreshed in run(session.browser.read_page(1000))
    call_ok(session, "finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []})
    assert org.pair == Pair("de", "de_DE")
    assert_no_secrets(tmp_path / "run", (refreshed, FAKE_TOKEN))


def test_the_tools_are_refused_without_passes(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org)
    session.passes = None
    run(session.start("--usecase UC-01"))
    for tool, args in (("checkpoint", {"name": "x"}), ("next_pass", {})):
        result = run(session.call(tool, args))
        assert "no passes" in result_text(result)
    assert org.writes == []


@pytest.mark.parametrize("exit_path", ["finish", "close", "end_passes", "start_error"])
def test_every_exit_restores_the_language(tmp_path, exit_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org, shows="xx" if exit_path == "start_error" else None)
    if exit_path == "start_error":
        with pytest.raises(SetupError, match="not in the pass's language"):
            run(session.start("x"))
        assert org.pair == Pair("en_US", "en_CA")  # switched, so it must be put back
    else:
        run(session.start("x"))
        run(session.call("next_pass", {}))
        assert org.pair == Pair("fr", "fr_CA")
    if exit_path == "finish":
        run(session.call("finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []}))
    elif exit_path == "end_passes":
        run(session.end_passes())
    else:
        run(session.close())
    assert org.pair == Pair("de", "de_DE")
    run(session.close())
    assert org.pair == Pair("de", "de_DE") and session.browser.closed


def test_a_language_the_browser_does_not_show_is_reported_by_next_pass(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    session.browser.shows = "en"  # the page stays English after the switch
    result = run(session.call("next_pass", {}))
    assert result.get("is_error") and "not in the pass's language" in result_text(result)
    run(session.close())
    assert org.pair == Pair("de", "de_DE")


def test_a_blocked_week_refuses_next_pass_and_the_run_goes_on(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    org.timecards = [timecard("a0X000000000009", "Draft")]
    result = run(session.call("next_pass", {}))
    assert "does not handle" in result_text(result) and org.pair == Pair("en_US", "en_CA")
    run(session.close())
    assert org.pair == Pair("de", "de_DE")


def test_a_finding_in_pass_two_does_not_get_pass_one_evidence(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org)
    run(session.start("x"))
    call_ok(session, "checkpoint", {"name": "home"})  # a pass 1 screenshot of this very page
    call_ok(session, "next_pass", {})
    call_ok(session, "report_finding", finding())
    assert not any("-p1-" in e for e in session.store.findings[0]["evidence"])
    call_ok(session, "checkpoint", {"name": "home"})
    call_ok(session, "report_finding", finding(target_text="Cancel"))
    assert "checkpoint-p2-home.png" in " ".join(session.store.findings[1]["evidence"])


def test_an_english_finding_in_pass_two_names_its_pass_one_checkpoint(tmp_path):
    """Run 20261208-105117: in pass 2 the agent saw an English problem at a state it checkpointed only in
    pass 1 (submit-dialog), and report_finding refused the name."""
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    call_ok(session, "checkpoint", {"name": "home"})
    call_ok(session, "checkpoint", {"name": "submit-dialog"})
    call_ok(session, "next_pass", {})
    call_ok(session, "checkpoint", {"name": "home"})
    english = finding(category="plural", locale="en", target_text=None, en_text="1 Saved timecards",
                      checkpoint="submit-dialog")
    french = dict(english, locale="target", target_text="1 cartes", en_text=None)
    assert "recorded (finding 1)" in result_text(run(session.call("report_finding", english)))
    assert "recorded (finding 2)" in result_text(run(session.call("report_finding", dict(english, checkpoint="home"))))
    assert "recorded (finding 3)" in result_text(run(session.call("report_finding", dict(english, checkpoint=None))))
    refused = result_text(run(session.call("report_finding", french)))  # a French finding: its own pass only
    assert "'submit-dialog' is not a checkpoint of this pass (checkpoints: home)" in refused, refused
    assert "recorded (finding 4)" in result_text(run(session.call("report_finding", dict(french, checkpoint="home"))))
    call_ok(session, "finish", {"summary": "done", "skipped_steps": [], "deleted_rows": []})

    findings = run_outputs(tmp_path / "run").document["findings"]
    assert [(f["pass"], f["checkpoint"], f["checkpoint_pass"]) for f in findings] == [
        (2, "submit-dialog", 1), (2, "home", 1), (2, None, None), (2, "home", 2)]
    # the evidence of an English finding is from the English pass: the checkpoint's own screenshot
    assert findings[0]["evidence"][0] == "screenshots/checkpoint-p1-submit-dialog.png"
    assert findings[1]["evidence"][0] == "screenshots/checkpoint-p1-home.png"
    assert all("-p2-" not in e for e in findings[2]["evidence"])
    assert findings[3]["evidence"][0] == "screenshots/checkpoint-p2-home.png"
    assert_report_is_rendered_from_the_outputs(tmp_path / "run")


def test_in_pass_two_an_english_finding_cannot_name_a_checkpoint_of_pass_two_only(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    call_ok(session, "next_pass", {})
    call_ok(session, "checkpoint", {"name": "only-in-two"})
    english = finding(category="plural", locale="en", target_text=None, en_text="x", checkpoint="only-in-two")
    text = result_text(run(session.call("report_finding", english)))
    assert "is not a checkpoint of pass 1 (a finding with locale en names a checkpoint of the English pass)" \
        " (checkpoints: none)" in text, text


def test_a_run_cleans_every_status_and_says_so(tmp_path):
    """Through the session: the adjust runs in the browser (event loop) while the sf thread waits."""
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted"), timecard(A3, "Approved"), timecard(A4, "Canceled")],
                 language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    started = run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    assert "2 timecards deleted (of them 1 rejected first), 1 Approved adjusted to Canceled, 1 Canceled left" in started
    assert session.browser.adjusted_in == "en_US:en_CA" and org.rejects == [WORKITEM]
    org.timecards.append(timecard(A5, "Approved"))
    second = result_text(run(session.call("next_pass", {})))
    assert "1 Approved adjusted to Canceled" in second and session.browser.adjusted_in == "en_US:en_CA"
    assert org.pair == Pair("fr", "fr_CA")
    call_ok(session, "finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []})
    document = run_outputs(tmp_path / "run").document
    first = document["run"]["passes"][0]
    assert (first["deleted_timecards"], first["rejected_timecards"], first["adjusted_timecards"],
            first["canceled_timecards"]) == ([A1, A2], [A2], [A3], [A4])
    assert_report_is_rendered_from_the_outputs(tmp_path / "run")
    events = run_outputs(tmp_path / "run").events
    assert events[0]["cleanup"] == {"pass": 1, "deleted": [A1, A2], "rejected": [A2], "adjusted": [A3],
                                    "canceled": [A4]}
    assert org.pair == Pair("de", "de_DE")


@pytest.mark.parametrize("lang", ["--lang fr:fr_CA", ""])
def test_the_start_refuses_an_org_that_is_not_a_sandbox_before_any_change(tmp_path, lang):
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], language="de", locale="de_DE", sandbox=False)
    session = make_session(tmp_path, org, target="fr:fr_CA" if lang else None)
    # with --lang the whoami before the language switch refuses (a SetupError); without it, the login link's
    # identity check (FakeBrowser passes the opener's error on; the real browser turns it into a SetupError)
    with pytest.raises((SetupError, RestError), match="Salesforce says this org is https://example.my.salesforce.com, not a "
                                         "sandbox: this tool works only with a Salesforce sandbox"):
        run(session.start(f"--usecase UC-01 {lang}".strip()))
    assert org.writes == [] and org.pair == Pair("de", "de_DE")  # refused before the first change
    assert not any("Organization" in str(c[3]) for c in org.calls)  # no extra request: userinfo says it


def test_a_failed_adjust_at_the_start_is_a_setup_error_and_restores(tmp_path):
    """The browser's ToolError reaches the start as a PassError (session._wire_adjust), then a SetupError,
    with the browser's own words."""
    org = PsaOrg([timecard(A1, "Approved")], language="de", locale="de_DE")
    session = make_session(tmp_path, org)

    async def broken(ids):
        raise ToolError("error: the page shows 0 Approved rows")

    session.browser.adjust_approved = broken
    with pytest.raises(SetupError) as caught:
        run(session.start("x"))
    assert str(caught.value) == "error: the page shows 0 Approved rows"
    assert org.deleted == [] and org.rejects == []  # the language switch was the only write
    run(session.close())
    assert org.pair == Pair("de", "de_DE")


# --- the login link is REST: one singleaccess call per opening, tokens fetched once -----------------------

def singleaccess(org):
    return [c for c in org.calls if c[2] == SINGLEACCESS]


def test_each_opening_is_one_singleaccess_call_with_staffs_token_and_the_cli_gives_one_token_per_role(tmp_path):
    org = PsaOrg([timecard(A1)], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    assert [c[0] for c in singleaccess(org)] == ["ts-staff"]
    call_ok(session, "next_pass", {})
    assert [(c[0], c[3]) for c in singleaccess(org)] == [("ts-staff", "/lightning/page/home")] * 2
    assert org.token_fetches == {"ts-staff": 1, "ts-manager": 1}
    assert not any(c[1] in ("PATCH", "DELETE", "POST") and c[2] == SINGLEACCESS for c in org.calls)


def test_a_run_without_lang_has_an_api_token_too_and_no_output_holds_it_or_the_login_link(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org, target=None)
    run(session.start("--usecase UC-01"))
    shown = call_ok(session, "read_page", {})
    assert FAKE_TOKEN not in shown and FRONTDOOR_SECRET not in shown and "[redacted]" in shown
    call_ok(session, "finish", {"summary": f"done {FAKE_TOKEN} {FRONTDOOR_URL}", "skipped_steps": [], "deleted_rows": []})
    assert [c[0] for c in singleaccess(org)] == ["ts-staff"] and org.token_fetches == {"ts-staff": 1}
    assert_no_secrets(tmp_path / "run", (FAKE_TOKEN, FRONTDOOR_SECRET, "frontdoor.jsp?otp"))


def test_the_lists_of_finish_reach_the_result_and_both_outputs_without_a_token(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    call_ok(session, "next_pass", {})
    result = call_ok(session, "finish", {
        "summary": "s", "skipped_steps": [{"passes": [1, 2], "step": "Log out", "reason": f"refused {FAKE_TOKEN}"}],
        "deleted_rows": [{"passes": [2], "row": "Analysis", "saved": True}]})
    assert "some use case steps not done (listed in the report)" in result and "language restored" in result
    out = run_outputs(tmp_path / "run")
    assert out.document["run"]["skipped_steps"][0]["step"] == "Log out"
    assert out.document["run"]["deleted_rows"] == [{"passes": [2], "row": "Analysis", "saved": True}]
    assert "· some use case steps not done (see below) |" in out.report and "| Analysis | 2 | yes |" in out.report
    assert_no_secrets(tmp_path / "run", (FAKE_TOKEN,))


def test_a_malformed_list_of_finish_is_named_without_its_value(tmp_path):
    """A value cut in the middle of a token would pass the redaction, which looks for the whole token."""
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    text = "x" * 280 + FAKE_TOKEN
    result = call_ok(session, "finish", {"summary": "s", "skipped_steps": text, "deleted_rows": []})
    assert "skipped_steps not recorded: $: type array" in result and "xxx" not in result
    assert_no_secrets(tmp_path / "run", (FAKE_TOKEN, FAKE_TOKEN[:12]))


def test_the_adjust_of_approved_timecards_opens_the_org_through_the_shared_connector(tmp_path):
    org = PsaOrg([timecard(A3, "Approved")], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    assert session.browser.adjusted_in == "en_US:en_CA"
    # the adjust's opening, its reload (drops the page's Unsaved copy), then the run's
    assert [c[0] for c in singleaccess(org)] == ["ts-staff"] * 3
    assert org.token_fetches == {"ts-staff": 1, "ts-manager": 1}
    call_ok(session, "finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []})


def test_start_run_and_next_pass_events_carry_the_timing_parts(tmp_path):
    org = PsaOrg([timecard(A3, "Approved")], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))  # the Approved adjust opens the org and reloads it
    call_ok(session, "next_pass", {})
    events = {e["tool"]: e for e in session.events}
    assert set(events["start_run"]["timing"]) == {"browser_start_s", "tokens_s", "cleanup_s", "opens", "language_check_s"}
    assert len(events["start_run"]["timing"]["opens"]) == 3
    assert all(set(o) == {"frontdoor_s", "load_s"} for o in events["start_run"]["timing"]["opens"])
    assert set(events["next_pass"]["timing"]) == {"cleanup_s", "context_s", "opens", "language_check_s"}
    assert len(events["next_pass"]["timing"]["opens"]) == 1
    assert "timing" not in events["start_run"]["result"]  # not shown to the agent


def test_a_checkpoint_returns_the_page_text_then_pass_twos_reference(two_pass_run):
    r = two_pass_run.results
    # pass 1: the head line, then the page text as read_page returns it (redacted); no reference
    assert r["first"].split("\n", 1)[0].startswith("checkpoint timecard-empty saved")
    assert "page text in en_US" in r["first"] and "reference" not in r["first"]
    assert FAKE_TOKEN not in r["first"] and FRONTDOOR_SECRET not in r["first"]
    # pass 2: the current text (fr) first, the English reference second, under its label
    now, label = r["reference"].index("page text in fr"), r["reference"].index("reference from pass 1")
    assert now < label and "page text in en_US" in r["reference"][label:]
    assert "page text in fr" in r["no_reference"] and "no reference: pass 1 has no checkpoint" in r["no_reference"]


def test_cancelling_the_start_waits_for_the_token_prefetch_thread(tmp_path):
    """The cancellation reaches the caller only after the sf CLI thread has finished (checked inside the loop:
    asyncio.run's executor shutdown would join the thread anyway)."""
    import threading
    from sfdoubles import INSTANCE
    from certinia_i18n_explorer.sf_rest import Connector

    org = PsaOrg()
    session = make_session(tmp_path, org, target=None)
    running, release, finished = threading.Event(), threading.Event(), []

    def source(role):
        running.set()
        release.wait(10)
        finished.append(role.alias)
        return "00DFAKE!blocked-token"

    session.rest = Connector(INSTANCE, source, transport=org.http, sleep=lambda s: None)

    async def scenario():
        task = asyncio.create_task(session.start("--usecase UC-01"))
        await asyncio.to_thread(running.wait, 10)
        asyncio.get_running_loop().call_later(0.3, release.set)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return list(finished)

    assert run(scenario()) == [ROLE.alias]


def gated(org, writes_before=0):
    """Hold the fake org's User update number `writes_before + 1` until released: (entered, release)."""
    entered, release = threading.Event(), threading.Event()

    def gate(values):
        if len(org.updates) == writes_before:
            entered.set()
            release.wait(10)
        return False

    org.fail_update = gate
    return entered, release


async def cancel_when(entered, release, task):
    """Cancel `task` once the gate is entered, release the gate 0.3 s later, and wait for the cancellation."""
    await asyncio.to_thread(entered.wait, 10)
    asyncio.get_running_loop().call_later(0.3, release.set)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    return release.is_set()  # the cancellation came out only after the sf thread had finished


def test_cancelling_the_start_during_the_language_switch_waits_for_it_and_the_close_restores(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    entered, release = gated(org)

    async def scenario():
        waited = await cancel_when(entered, release, asyncio.create_task(session.start("--usecase UC-01 --lang fr:fr_CA")))
        await session.close()  # what Explorer.start_run does on every way out of a start
        return waited

    assert run(scenario()) is True
    assert org.pair == Pair("de", "de_DE") and session.passes.restored is True


def test_cancelling_next_pass_during_the_language_switch_waits_for_it_and_the_close_restores(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)

    async def scenario():
        await session.start("--usecase UC-01 --lang fr:fr_CA")
        entered, release = gated(org, writes_before=len(org.updates))
        waited = await cancel_when(entered, release, asyncio.create_task(session.call("next_pass", {})))
        await session.close()
        return waited

    assert run(scenario()) is True
    assert org.pair == Pair("de", "de_DE") and session.passes.restored is True


def test_a_failed_start_whose_restore_fails_too_says_so_in_both_outputs(tmp_path):
    """The start switched to the baseline for the Approved adjust, the adjust failed, then the restore failed:
    no pass was completed, and the report must still say the language is not back."""
    org = PsaOrg([timecard(A1, "Approved")], language="de", locale="de_DE", fail_update=lambda v: "de_DE" in v)
    session = make_session(tmp_path, org)

    async def broken(ids):
        raise ToolError("error: the page shows 0 Approved rows")

    session.browser.adjust_approved = broken
    with pytest.raises(SetupError):
        run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    run(session.close())
    assert org.pair == Pair("en_US", "en_CA") and session.passes.restored is False
    document = run_outputs(tmp_path / "run").document
    assert (document["run"]["passes"], document["run"]["language_restored"]) == ([], False)
    assert "| User's language | `de:de_DE` · NOT restored: set it back by hand |" in \
        (tmp_path / "run" / "report.md").read_text("utf-8")


def test_a_token_in_a_key_of_an_output_is_redacted_too(tmp_path):
    """observe() keys the transcript's counts by model and effort names: text the run does not control."""
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    assert FAKE_TOKEN not in json.dumps(session._redacted({FAKE_TOKEN: {"model": FAKE_TOKEN}}))
    call_ok(session, "finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []})


def test_a_browser_that_fails_to_close_still_gets_the_language_back_and_the_outputs_written(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    call_ok(session, "next_pass", {})

    async def broken():
        raise RuntimeError("the browser is gone")

    session.browser.close = broken
    with pytest.raises(RuntimeError, match="the browser is gone"):
        run(session.close())
    assert org.pair == Pair("de", "de_DE")
    assert run_outputs(tmp_path / "run").document["run"]["language_restored"] is True


# --- the fill arguments, refused before the browser (from test_grid_cell.py: no Chromium needed) ----------

@pytest.mark.parametrize("args, message", [
    ({"target": {"row": "Analysis", "column": "Mon 7"}, "values": {"Mon 7": "8"}}, "values is a non-empty object"),
    ({"target": {"role": "textbox", "name": "Hours"}, "values": {"Mon 7": "8"}}, "values is a non-empty object"),
    ({"target": {"column": "Mon 7"}, "values": {"Mon 7": "8"}}, "values is a non-empty object"),
    ({"target": {"row": "Analysis"}, "values": {}}, "values is a non-empty object"),
    ({"target": {"row": "Analysis"}, "values": {"Mon 7": 8}}, "values is a non-empty object"),
    ({"target": {"row": "Analysis"}, "values": ["8"]}, "values is a non-empty object"),
    ({"target": {"row": "Analysis"}, "value": "8", "values": {"Mon 7": "8"}}, "exactly one of value"),
    ({"target": {"row": "Analysis"}}, "exactly one of value"),
])
def test_a_row_fill_with_the_wrong_arguments_is_an_error_and_changes_nothing(tmp_path, args, message):
    session = make_session(tmp_path, PsaOrg(), target=None)
    run(session.start("--usecase UC-01"))
    result = run(session.call("fill", args))  # FakeBrowser has no fill: a call to the browser is another error
    assert result.get("is_error") and message in result_text(result), result_text(result)
    call_ok(session, "finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []})
