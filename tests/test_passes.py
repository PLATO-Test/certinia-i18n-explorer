"""The two passes of a Salesforce run: --lang, the cleanup, next_pass, checkpoint and the restore.

The Salesforce org is a fake (tests/sfdoubles.py: a User with a language, a Contact, timecard headers, the REST
API and the sf CLI's token fetch); the browser is a stub.
"""

import asyncio
import json
import threading
import time
from types import SimpleNamespace

import pytest

from certinia_i18n_explorer import coverage
from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import Org, SetupError, ToolError
from certinia_i18n_explorer.report_md import render
from certinia_i18n_explorer.passes import PassError, PassRecord, browser_locale, lang_matches
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.sf_rest import Response, RestError
from helpers import isolated_environment
from sfdoubles import (DATA, SINGLEACCESS, FAKE_TOKEN, LOGIN_ACCESS, FRONTDOOR_SECRET, FRONTDOOR_URL, MANAGER, MANAGER_ID, MANAGER_TOKEN, OTHER_ID, ROLE,
                       WORKITEM, Adjuster,
                       FakeBrowser, FakePage, PsaOrg, call_ok, connector, make_session, passes, result_text, run, timecard)


# --- the language check -------------------------------------------------------------------

@pytest.mark.parametrize("html, ok", [("fr", True), ("fr-CA", True), ("en-US", False), (None, False), ("", False)])
def test_the_browser_language_check(html, ok):
    assert lang_matches(Pair("fr", "fr_CA"), html) is ok


# --- the cleanup ----------------------------------------------------------------------------

A1, A2, A3, A4, A5 = ("a0X00000000000%d" % i for i in range(1, 6))


def test_the_scan_writes_nothing():
    org = PsaOrg([timecard(A1), timecard(A2, "Approved")])
    rows = passes(org).scan()
    assert [(r["Id"], r["pse__Status__c"]) for r in rows] == [(A1, "Saved"), (A2, "Approved")]
    assert org.writes == []


def test_saved_and_rejected_are_deleted_by_id_and_canceled_is_skipped_and_listed():
    org = PsaOrg([timecard(A1), timecard(A2, "Rejected"), timecard(A3, "Canceled")])
    record = passes(org).begin()
    assert record.deleted == [A1, A2] and org.deleted == [A1, A2]
    assert record.canceled == [A3] and record.rejected == [] and record.adjusted == []
    assert [t["Id"] for t in org.timecards] == [A3]
    assert [(c[0], c[1]) for c in org.writes if c[1] == "DELETE"] == [("ts-staff", "DELETE")] * 2
    assert not any(c[0] == "ts-manager" for c in org.calls)  # no manager call, no workitem read
    assert not any("ProcessInstanceWorkitem" in str(c[3]) for c in org.calls)


def test_nothing_to_clean():
    org = PsaOrg()
    record = passes(org).begin()
    assert (record.deleted, record.rejected, record.adjusted, record.canceled) == ([], [], [], [])
    assert org.deleted == [] and org.rejects == []


def test_a_submitted_timecard_is_rejected_by_the_manager_then_deleted_by_staff():
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")])
    record = passes(org).begin()
    assert (record.deleted, record.rejected) == ([A1, A2], [A2]) and org.rejects == [WORKITEM]
    assert org.timecards == []
    # the order: the workitem is read and the approver checked before any write; Saved first; then the
    # Reject as the manager, the re-read of the header, the delete as staff
    log = org.log
    assert log.index("workitems") < log.index(f"delete:{A1}") < log.index("manager:reject")
    assert log.index("manager:reject") < log.index("scan", log.index("manager:reject")) < log.index(f"delete:{A2}")


@pytest.mark.parametrize("org_args, message", [
    ({"workitem_actor": OTHER_ID}, "not Pending for the Manager"),
    ({"workitem_status": "Removed"}, "not Pending for the Manager"),
    ({"workitems": []}, "has 0 approval workitems"),
    ({"workitems": [{"Id": WORKITEM, "ActorId": MANAGER_ID, "ProcessInstance": {"Status": "Pending", "TargetObjectId": A2}}] * 2},
     "has 2 approval workitems"),
    ({"manager": None}, "has no Manager"),
    ({"manager": "someone@else.test"}, "not a role of the run config"),
    ({"manager_alias_user": "other@example.com.test"}, "is other@example.com.test, expected"),
    ({"manager_id": OTHER_ID}, "role manager .* is not the Manager of staff"),
    ({"production_aliases": {MANAGER.alias}}, "not a sandbox"),  # staff's org is a sandbox, the manager's is not
    ({"workitems": [{"Id": "04i' OR Id != '", "ActorId": MANAGER_ID,
                     "ProcessInstance": {"Status": "Pending", "TargetObjectId": A2}}]}, "is not a record Id"),
])
def test_a_submitted_timecard_that_cannot_be_rejected_stops_before_any_write(org_args, message):
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], **org_args)
    with pytest.raises(PassError, match=message):
        passes(org).begin()
    assert org.writes == [] and org.deleted == [] and org.rejects == []  # not even the Saved one
    assert org.pair == Pair("en_US", "en_CA")


def test_a_submitted_timecard_with_no_manager_role_in_the_config_stops_before_any_write():
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")])
    with pytest.raises(PassError, match="not a role of the run config"):
        passes(org, roles=(ROLE,)).begin()
    assert org.writes == []


def test_the_managers_login_failure_is_a_pass_error_with_the_fix():
    org = PsaOrg([timecard(A2, "Submitted")], manager_logged_in=False)
    with pytest.raises(PassError, match=r"(?s)manager.*not-logged-in.*/i18n-setup"):
        passes(org).begin()
    assert org.writes == []


def test_a_reject_that_is_not_accepted_deletes_nothing_more_and_names_the_status():
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], reject_ok=False)
    with pytest.raises(PassError) as caught:
        passes(org).begin()
    assert "not accepted" in str(caught.value) and f"deleted {A1}" in str(caught.value)
    assert "HTTP 400 INVALID_OPERATION: boom" in str(caught.value) and "stack" not in str(caught.value)
    assert [t["Id"] for t in org.timecards] == [A2]


@pytest.mark.parametrize("effect", ["none", "flag", "gone"])
def test_a_reject_that_is_accepted_but_does_not_take_effect_deletes_nothing_more(effect):
    """The API answered success, but the re-read does not show the header Rejected and out of approval: a
    timecard still in approval is never deleted."""
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], reject_effect=effect)
    with pytest.raises(PassError, match=f"timecard {A2} is not Rejected after the approver's Reject; it is not deleted"):
        passes(org).begin()
    assert org.rejects == [WORKITEM] and org.deleted == [A1]


def test_two_submitted_timecards_are_each_rejected_by_their_own_workitem_then_deleted():
    org = PsaOrg([timecard(A1, "Submitted"), timecard(A2, "Submitted")])
    record = passes(org).begin()
    assert org.rejects == [WORKITEM, "04iFAKE00000002"] and sorted(org.deleted) == sorted([A1, A2])
    assert sorted(record.rejected) == sorted([A1, A2]) and org.timecards == []


def test_a_reject_the_api_answers_without_rejecting_deletes_nothing_more():
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], reject_status="Pending")
    with pytest.raises(PassError, match=rf"Reject of workitem {WORKITEM} was not accepted \(instanceStatus Pending\)"):
        passes(org).begin()
    assert org.deleted == [A1] and [t["Id"] for t in org.timecards] == [A2]


def test_a_scan_row_that_is_not_a_record_id_means_no_write_at_all():
    org = PsaOrg([timecard(A1), timecard("a0X0' OR Id != '")], language="de", locale="de_DE")
    with pytest.raises(PassError, match="which is not a record Id; nothing was written"):
        passes(org).begin()
    assert org.writes == [] and org.pair == Pair("de", "de_DE")


def test_unknown_status_stops_before_any_write():
    org = PsaOrg([timecard(A1), timecard(A2, "Draft")])
    with pytest.raises(PassError, match=rf"{A2} \(Draft\).*nothing was written"):
        passes(org).begin()
    assert org.writes == [] and org.pair == Pair("en_US", "en_CA")


def test_an_approved_timecard_without_a_browser_stops_before_any_write():
    org = PsaOrg([timecard(A1), timecard(A2, "Approved")])
    with pytest.raises(PassError, match="no browser"):
        passes(org).begin()
    assert org.writes == []


def test_approved_timecards_are_adjusted_once_in_the_baseline_language_in_pass_one():
    org = PsaOrg([timecard(A1), timecard(A2, "Approved"), timecard(A3, "Approved")], language="de", locale="de_DE")
    adjust = Adjuster(org)
    p = passes(org, adjust=adjust)
    record = p.begin()
    assert adjust.calls == [([A2, A3], "en_US:en_CA")]  # once, with exactly these Ids, after the switch to the baseline
    assert (record.deleted, record.adjusted, record.canceled) == ([A1], [A2, A3], [])
    assert org.pair == Pair("en_US", "en_CA")


def test_approved_timecards_are_adjusted_before_the_switch_to_the_target_in_pass_two():
    org = PsaOrg(language="de", locale="de_DE")
    adjust = Adjuster(org)
    p = passes(org, adjust=adjust)
    p.begin()
    org.timecards = [timecard(A1, "Approved")]
    record = p.next_pass()
    assert adjust.calls == [([A1], "en_US:en_CA")] and record.adjusted == [A1]
    assert org.pair == Pair("fr", "fr_CA")


def test_an_adjust_that_leaves_a_timecard_not_canceled_stops_the_pass_and_the_target_is_not_set():
    org = PsaOrg(language="de", locale="de_DE")
    p = passes(org, adjust=Adjuster(org, cancel=False))
    p.begin()
    org.timecards = [timecard(A1, "Approved")]
    with pytest.raises(PassError, match=rf"not Canceled: {A1} \(Approved\).*adjusted {A1}"):
        p.next_pass()
    assert org.pair == Pair("en_US", "en_CA") and len(p.records) == 1


def test_an_adjust_that_raises_is_a_pass_error_naming_what_was_done():
    org = PsaOrg([timecard(A1), timecard(A2, "Approved")])

    def broken(ids):
        raise RuntimeError("the grid row was gone")

    with pytest.raises(PassError, match=rf"the grid row was gone.*deleted {A1}"):
        passes(org, adjust=broken).begin()


def test_an_adjust_that_returns_other_ids_stops():
    org = PsaOrg([timecard(A2, "Approved")])
    with pytest.raises(PassError, match="the browser adjusted"):
        passes(org, adjust=lambda ids: []).begin()


def test_a_final_scan_with_anything_but_canceled_stops_the_pass():
    org = PsaOrg()
    p = passes(org)
    real = p.scan
    seen = []

    def scan():
        rows = real()
        seen.append(rows)
        if len(seen) == 2:  # the final scan: something appeared in the week meanwhile
            rows = rows + [timecard(A5, "Saved")]
        return rows

    p.scan = scan
    with pytest.raises(PassError, match=rf"still holds: {A5} \(Saved\)"):
        p.begin()


def test_no_unique_resource_contact_stops_the_cleanup():
    org = PsaOrg([timecard(A1)], contacts=2)
    with pytest.raises(PassError, match="expected one resource Contact"):
        passes(org).begin()
    assert org.writes == []


def test_a_failed_delete_names_what_was_done_before():
    org = PsaOrg([timecard(A1), timecard(A2)], fail_delete=A2)
    with pytest.raises(PassError, match=rf"ENTITY_IS_LOCKED.*done before the failure: deleted {A1}"):
        passes(org).begin()


def test_a_value_that_is_not_a_record_id_is_never_deleted():
    org = PsaOrg()
    with pytest.raises(PassError, match="not a record Id"):
        passes(org)._delete(["a0X0' OR Id != '"], PassRecord(1, Pair("en_US", "en_CA")))
    assert org.writes == []


# --- the pass state machine ---------------------------------------------------------------------

def test_begin_saves_the_original_cleans_and_sets_en_us():
    org = PsaOrg([timecard("a0X000000000001")], language="de", locale="de_DE")
    p = passes(org)
    record = p.begin()
    assert (record.number, str(record.pair), record.deleted) == (1, "en_US:en_CA", ["a0X000000000001"])
    assert p.original == Pair("de", "de_DE") and org.pair == Pair("en_US", "en_CA")
    # the scan comes before the first write (later reads are the re-reads that confirm the result)
    first_write = next(i for i, c in enumerate(org.calls) if c[1] in ("PATCH", "DELETE"))
    assert any("FROM pse__Timecard_Header__c" in str(c[3]) for c in org.calls[:first_write])


def test_a_blocked_week_stops_begin_before_any_write():
    org = PsaOrg([timecard("a0X000000000001", "Draft")])
    p = passes(org)
    with pytest.raises(PassError, match="does not handle"):
        p.begin()
    assert org.writes == [] and org.pair == Pair("en_US", "en_CA")
    assert p.restore() and org.writes == []  # nothing to put back


def test_next_pass_switches_to_the_target_once():
    org = PsaOrg()
    p = passes(org)
    p.begin()
    record = p.next_pass()
    assert (record.number, str(record.pair)) == (2, "fr:fr_CA") and org.pair == Pair("fr", "fr_CA")
    with pytest.raises(PassError, match="already called"):
        p.next_pass()
    assert len(p.records) == 2


def test_next_pass_before_begin_is_refused():
    with pytest.raises(PassError, match="not begun"):
        passes(PsaOrg()).next_pass()


def test_a_blocked_week_in_pass_two_keeps_pass_one_and_allows_a_retry():
    org = PsaOrg()
    p = passes(org)
    p.begin()
    org.timecards = [timecard("a0X000000000009", "Draft")]
    with pytest.raises(PassError, match="does not handle"):
        p.next_pass()
    assert org.pair == Pair("en_US", "en_CA") and len(p.records) == 1
    org.timecards = []
    assert p.next_pass().number == 2


def test_a_target_the_org_does_not_have_is_refused_before_any_write():
    org = PsaOrg(timecards=[timecard("a0X000000000001")])
    with pytest.raises(PassError, match="not an active"):
        passes(org, "fr:xx_XX").begin()
    assert org.writes == []


def test_restore_puts_the_original_back_and_can_be_repeated():
    org = PsaOrg(language="de", locale="de_DE")
    p = passes(org)
    p.begin()
    p.next_pass()
    assert p.restore() == "language restored to de:de_DE"
    assert org.pair == Pair("de", "de_DE") and p.restored is True
    writes = len(org.writes)
    assert p.restore() == "language restored to de:de_DE" and len(org.writes) == writes


def test_a_failed_restore_is_reported_and_retried():
    org = PsaOrg(language="de", locale="de_DE")  # differs from the baseline, so restore writes
    p = passes(org)
    p.begin()
    org.fail_update = lambda values: True
    assert "could not restore" in p.restore() and p.restored is False and "/i18n-setup" in p.restore_error
    org.fail_update = None
    assert p.restore().startswith("language restored") and p.restored is True


def test_checkpoint_names_and_references():
    p = passes(PsaOrg())
    p.begin()
    for bad in ("", "a b", "../x", "x" * 61, 5, "-x"):
        with pytest.raises(PassError, match="1-60 characters"):
            p.check_name(bad)
    assert p.reference("a") is None
    p.current.checkpoints[p.check_name("a")] = SimpleNamespace(url="u", text="t")
    with pytest.raises(PassError, match="already exists"):
        p.check_name("a")
    p.next_pass()
    assert p.check_name("a") == "a"  # a name is used once per pass, not once per run
    assert p.reference("a").text == "t" and p.reference("b") is None and p.names(1) == ["a"]


# --- the session: the tools and every way out -----------------------------------------------------

@pytest.fixture(scope="module")
def two_pass_run(tmp_path_factory):
    """One whole run with two passes, shared by the tests below: start (the week holds a Saved and a Submitted
    timecard), a checkpoint, next_pass, the same checkpoint and a new one, a second next_pass, a finding, a
    refused finding, finish. The page shows a login link and the finding quotes it (outputs must hide it)."""
    folder = tmp_path_factory.mktemp("two-passes")
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], language="de", locale="de_DE")
    session = make_session(folder, org)
    finding = {"category": "missing_translation", "severity": "low", "locale": "target",
               "element": None, "target_text": "Save", "en_text": None,
               "suggested_fix": None, "description": f"d {FRONTDOOR_URL} {FRONTDOOR_SECRET}",
               "checkpoint": "timecard-empty"}

    async def scenario():
        r = {"start": await session.start("--role staff --lang fr:fr_CA")}
        r["first"] = await session.call("checkpoint", {"name": "timecard-empty"})
        r["next"] = await session.call("next_pass", {})
        r["reference"] = await session.call("checkpoint", {"name": "timecard-empty"})
        r["no_reference"] = await session.call("checkpoint", {"name": "only-in-two"})
        r["next_again"] = await session.call("next_pass", {})
        r["finding"] = await session.call("report_finding", finding)
        r["bad_finding"] = await session.call("report_finding", dict(finding, checkpoint="nope"))
        r["finish"] = await session.call("finish", {"summary": f"done {MANAGER_TOKEN}"})  # the Reject's token
        return r

    with isolated_environment(folder):  # a module fixture runs before conftest.py's autouse one
        results = run(scenario())
    assert org.unexpected == []  # (the autouse check in conftest.py does not cover a module fixture)
    run_dir = session.run_dir
    return SimpleNamespace(
        org=org, session=session, run_dir=run_dir, results={k: v if isinstance(v, str) else result_text(v)
                                                            for k, v in results.items()},
        errors={k for k, v in results.items() if isinstance(v, dict) and v.get("is_error")},
        events=[json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text("utf-8").splitlines()],
        document=json.loads((run_dir / "findings.json").read_text("utf-8")))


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
    assert_no_secrets(two_pass_run.run_dir)


def assert_report_is_rendered_from_the_outputs(run_dir):
    """report.md is findings.json and the trajectory's coverage, rendered (the renderer: test_report_md.py)."""
    document = json.loads((run_dir / "findings.json").read_text("utf-8"))
    events = [json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text("utf-8").splitlines()]
    expected = render(document, coverage.build(events))
    assert (run_dir / "report.md").read_text("utf-8") == expected


SECRETS = (FAKE_TOKEN, MANAGER_TOKEN, "00DFAKE!", "SECRET-TOKEN", FRONTDOOR_SECRET, "frontdoor.jsp?otp")


def assert_no_secrets(run_dir):
    """No token in any output file of a run: the API tokens (staff's, the manager's, the refreshed ones), the
    Aura token and the frontdoor URL's one-time token."""
    files = [f for f in run_dir.rglob("*") if f.is_file() and f.suffix != ".png"]
    assert {f.name for f in files} >= {"findings.json", "report.md", "trajectory.jsonl", "p1-timecard-empty.txt"}
    for file in files:
        content = file.read_text(encoding="utf-8")
        for secret in SECRETS:
            assert secret not in content, (file.name, secret)


# --- a scan that is not a whole answer -------------------------------------------------------------

@pytest.mark.parametrize("answer", [
    Response(200, b""), Response(200, b"{}"), Response(200, b'{"records": []}'),
    Response(200, b'{"records": [], "done": false}'), Response(200, b'{"records": [{"Id": "x"}], "done": false}')])
def test_a_malformed_scan_answer_means_no_write_at_all(answer):
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], language="de", locale="de_DE", scan_answer=answer)
    with pytest.raises(PassError, match="not a query result page|nextRecordsUrl"):
        passes(org).begin()
    assert org.writes == [] and org.deleted == [] and org.rejects == []
    assert org.pair == Pair("de", "de_DE")


def test_an_empty_answer_cannot_pass_the_final_scan():
    org = PsaOrg([timecard(A1)], language="de", locale="de_DE")
    p = passes(org)
    real = org._query

    def query(alias, soql):
        if "FROM pse__Timecard_Header__c" in soql and org.deleted:  # the final scan: an empty answer
            return Response(200, b"")
        return real(alias, soql)

    org._query = query
    with pytest.raises(PassError, match="not a query result page"):
        p.begin()
    assert org.updates == [] and org.pair == Pair("de", "de_DE")  # not switched on an unconfirmed week


# --- the API tokens --------------------------------------------------------------------------------

def test_every_role_fetches_its_token_once_in_a_run_with_two_passes():
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")])
    p = passes(org)
    p.begin()
    org.timecards.append(timecard(A3, "Submitted"))
    p.next_pass()
    assert org.rejects == [WORKITEM, WORKITEM] and org.token_fetches == {"ts-staff": 1, "ts-manager": 1}
    assert p.secrets() == (FAKE_TOKEN, MANAGER_TOKEN)


def test_the_reject_goes_with_the_managers_token_and_the_rest_with_staffs():
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")])
    passes(org).begin()
    who = {(c[0], c[1]) for c in org.calls}
    assert ("ts-manager", "POST") in who and ("ts-manager", "DELETE") not in who and ("ts-manager", "PATCH") not in who
    assert ("ts-staff", "POST") not in who
    assert [c[0] for c in org.calls if c[1] in ("DELETE", "PATCH")] == ["ts-staff"] * 3  # the user, A1, A2
    assert {c[0] for c in org.calls if c[1] == "GET" and "ProcessInstanceWorkitem" in str(c[3])} == {"ts-staff"}


def test_an_expired_token_is_refreshed_once_and_the_run_goes_on(tmp_path):
    org = PsaOrg([timecard(A1)], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))
    call_ok(session, "checkpoint", {"name": "timecard-empty"})
    org.expire("ts-staff")  # between the two passes
    org.timecards.append(timecard(A2))
    call_ok(session, "next_pass", {})
    assert org.token_fetches == {"ts-staff": 2, "ts-manager": 1} and org.deleted == [A1, A2] and org.pair == Pair("fr", "fr_CA")
    refreshed = f"{FAKE_TOKEN}-2"
    assert set(session.passes.secrets()) == {FAKE_TOKEN, MANAGER_TOKEN, refreshed}
    call_ok(session, "checkpoint", {"name": "timecard-empty"})  # the page shows the refreshed token
    assert refreshed in run(session.browser.read_page(1000))
    call_ok(session, "finish", {"summary": "s"})
    assert org.pair == Pair("de", "de_DE")
    for file in (tmp_path / "run").rglob("*"):
        if file.is_file() and file.suffix != ".png":
            assert refreshed not in file.read_text("utf-8") and FAKE_TOKEN not in file.read_text("utf-8"), file.name


def test_a_token_that_expires_during_the_cleanup_is_refreshed_and_nothing_is_done_twice():
    org = PsaOrg([timecard(A1), timecard(A2), timecard(A3)], expire_after={"ts-staff": 7})
    record = passes(org).begin()
    assert org.token_fetches == {"ts-staff": 2} and record.deleted == [A1, A2, A3] and org.deleted == [A1, A2, A3]


def test_a_refresh_that_does_not_help_stops_the_pass_with_the_fix_and_the_restore_is_still_attempted():
    org = PsaOrg([timecard(A1)], language="de", locale="de_DE", refresh_fails={"ts-staff"})
    p = passes(org)
    p.begin()
    org.expire("ts-staff")
    writes = len(org.writes)
    with pytest.raises(PassError, match="/i18n-setup"):
        p.next_pass()
    assert len(org.writes) == writes and len(p.records) == 1  # nothing written after it
    assert "could not restore" in p.restore() and p.restored is False  # it tried, with the dead token
    assert org.pair == Pair("en_US", "en_CA")  # the language stays as the pass left it


def test_the_tools_are_refused_without_passes(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org)
    session.passes = None
    run(session.start("--role staff"))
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
        run(session.call("finish", {"summary": "s"}))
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


def test_a_failed_restore_reaches_the_agent_and_blocks_the_next_run(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    org.fail_update = lambda values: True
    result = result_text(run(session.call("finish", {"summary": "s"})))
    assert "could not restore" in result and "/i18n-setup" in result
    explorer = Explorer()
    explorer.session = session
    run(explorer.close())
    assert explorer.unrestored and "de:de_DE" in explorer.unrestored
    monkeypatch.setattr(server_module, "salesforce",
                        lambda opts: server_module.SalesforceRun("https://x.my.salesforce.com/", None, None))
    monkeypatch.setattr(server_module, "passes_for", lambda opts, sf: None)
    refused = run(explorer.start_run("--role staff --lang fr:fr_CA"))
    assert refused.is_error and "could not restore" in refused.content[0].text


def test_a_blocked_start_closes_the_session_and_restores(tmp_path, monkeypatch):
    """A SetupError at the start (here: a blocked week) is an error result, with the language untouched."""
    org = PsaOrg([timecard("a0X000000000001", "Draft")], language="de", locale="de_DE")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(server_module, "salesforce",
                        lambda opts: server_module.SalesforceRun(
                            "https://example.my.salesforce.com/lightning/page/home",
                            Org.from_instance_url("https://example.my.salesforce.com"), lambda: ""))
    monkeypatch.setattr(server_module, "passes_for", lambda opts, sf: passes(org, opts.lang))

    async def go():
        explorer = Explorer()

        class Stub(FakeBrowser):
            def __init__(self, *a, **kw):
                super().__init__(org)

        monkeypatch.setattr(server_module, "BrowserSession", Stub)
        return await explorer.start_run("--role staff --lang fr:fr_CA")

    result = run(go())
    assert result.is_error and "does not handle" in result.content[0].text
    assert org.pair == Pair("de", "de_DE") and org.writes == []


def test_a_finding_in_pass_two_does_not_get_pass_one_evidence(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org)
    run(session.start("x"))
    call_ok(session, "checkpoint", {"name": "home"})  # a pass 1 screenshot of this very page
    call_ok(session, "next_pass", {})
    finding = {"category": "missing_translation", "severity": "low", "locale": "target",
               "element": None, "target_text": "Save", "en_text": None, "suggested_fix": None,
               "description": "d"}
    call_ok(session, "report_finding", finding)
    assert not any("-p1-" in e for e in session.store.findings[0]["evidence"])
    call_ok(session, "checkpoint", {"name": "home"})
    call_ok(session, "report_finding", dict(finding, target_text="Cancel"))
    assert "checkpoint-p2-home.png" in " ".join(session.store.findings[1]["evidence"])


def test_an_english_finding_in_pass_two_names_its_pass_one_checkpoint(tmp_path):
    """Run 20261208-105117: in pass 2 the agent saw an English problem at a state it checkpointed only in
    pass 1 (submit-dialog), and report_finding refused the name."""
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--role staff --lang fr:fr_CA"))
    call_ok(session, "checkpoint", {"name": "home"})
    call_ok(session, "checkpoint", {"name": "submit-dialog"})
    call_ok(session, "next_pass", {})
    call_ok(session, "checkpoint", {"name": "home"})
    english = {"category": "plural", "severity": "low", "locale": "en",
               "element": None, "target_text": None, "en_text": "1 Saved timecards", "suggested_fix": None,
               "description": "d", "checkpoint": "submit-dialog"}
    french = dict(english, locale="target", target_text="1 cartes", en_text=None)
    assert "recorded (finding 1)" in result_text(run(session.call("report_finding", english)))
    assert "recorded (finding 2)" in result_text(run(session.call("report_finding", dict(english, checkpoint="home"))))
    assert "recorded (finding 3)" in result_text(run(session.call("report_finding", dict(english, checkpoint=None))))
    refused = result_text(run(session.call("report_finding", french)))  # a French finding: its own pass only
    assert "'submit-dialog' is not a checkpoint of this pass (checkpoints: home)" in refused, refused
    assert "recorded (finding 4)" in result_text(run(session.call("report_finding", dict(french, checkpoint="home"))))
    call_ok(session, "finish", {"summary": "done"})

    findings = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["findings"]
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
    run(session.start("--role staff --lang fr:fr_CA"))
    call_ok(session, "next_pass", {})
    call_ok(session, "checkpoint", {"name": "only-in-two"})
    finding = {"category": "plural", "severity": "low", "locale": "en",
               "element": None, "target_text": None, "en_text": "x",
               "suggested_fix": None, "description": "d", "checkpoint": "only-in-two"}
    text = result_text(run(session.call("report_finding", finding)))
    assert "is not a checkpoint of pass 1 (a finding with locale en names a checkpoint of the English pass)" \
        " (checkpoints: none)" in text, text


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
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    assert document["run"]["language_restored"] is True


def test_a_run_cleans_every_status_and_says_so(tmp_path):
    """Through the session: the adjust runs in the browser (event loop) while the sf thread waits."""
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted"), timecard(A3, "Approved"), timecard(A4, "Canceled")],
                 language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    started = run(session.start("--role staff --lang fr:fr_CA"))
    assert "2 timecards deleted (of them 1 rejected first), 1 Approved adjusted to Canceled, 1 Canceled left" in started
    assert session.browser.adjusted_in == "en_US:en_CA" and org.rejects == [WORKITEM]
    org.timecards.append(timecard(A5, "Approved"))
    second = result_text(run(session.call("next_pass", {})))
    assert "1 Approved adjusted to Canceled" in second and session.browser.adjusted_in == "en_US:en_CA"
    assert org.pair == Pair("fr", "fr_CA")
    call_ok(session, "finish", {"summary": "s"})
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    first = document["run"]["passes"][0]
    assert (first["deleted_timecards"], first["rejected_timecards"], first["adjusted_timecards"],
            first["canceled_timecards"]) == ([A1, A2], [A2], [A3], [A4])
    assert_report_is_rendered_from_the_outputs(tmp_path / "run")
    events = [json.loads(line) for line in (tmp_path / "run" / "trajectory.jsonl").read_text("utf-8").splitlines()]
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
        run(session.start(f"--role staff {lang}".strip()))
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


@pytest.mark.parametrize("pair, expected", [
    (Pair("en_US", "en_CA"), "en-US"), (Pair("fr", "fr_CA"), "fr-CA"), (Pair("de", "de_DE"), "de-DE"),
    (Pair("zh_CN", "zh_CN"), "zh-CN"), (Pair("pt_BR", "pt_BR"), "pt-BR")])
def test_the_browser_locale_of_a_pass(pair, expected):
    assert browser_locale(pair) == expected


def test_a_start_error_never_shows_an_api_token(tmp_path, monkeypatch):
    """A SetupError after the token was fetched (here: the page cannot be opened) reaches start_run's result
    redacted, whatever words it carries."""
    org = PsaOrg(language="de", locale="de_DE")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(server_module, "salesforce",
                        lambda opts: server_module.SalesforceRun(
                            "https://example.my.salesforce.com/lightning/page/home",
                            Org.from_instance_url("https://example.my.salesforce.com"), lambda: ""))
    monkeypatch.setattr(server_module, "passes_for", lambda opts, sf: passes(org, opts.lang))

    class Stub(FakeBrowser):
        def __init__(self, *a, **kw):
            super().__init__(org)

        async def open_org(self):
            raise SetupError(f"cannot open the page: {FAKE_TOKEN} twice: {FAKE_TOKEN}")

    monkeypatch.setattr(server_module, "BrowserSession", Stub)
    result = run(Explorer().start_run("--role staff --lang fr:fr_CA"))
    text = result.content[0].text
    assert result.is_error and "cannot open the page" in text and "00DFAKE!" not in text
    assert org.pair == Pair("de", "de_DE")


# --- the login link is REST: one singleaccess call per opening, tokens fetched once -----------------------

def singleaccess(org):
    return [c for c in org.calls if c[2] == SINGLEACCESS]


def test_each_opening_is_one_singleaccess_call_with_staffs_token_and_the_cli_gives_one_token_per_role(tmp_path):
    org = PsaOrg([timecard(A1)], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))
    assert [c[0] for c in singleaccess(org)] == ["ts-staff"]
    call_ok(session, "next_pass", {})
    assert [(c[0], c[3]) for c in singleaccess(org)] == [("ts-staff", "/lightning/page/home")] * 2
    assert org.token_fetches == {"ts-staff": 1, "ts-manager": 1}
    assert not any(c[1] in ("PATCH", "DELETE", "POST") and c[2] == SINGLEACCESS for c in org.calls)


def test_a_run_without_lang_has_an_api_token_too_and_no_output_holds_it_or_the_login_link(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org, target=None)
    run(session.start("--role staff"))
    shown = call_ok(session, "read_page", {})
    assert FAKE_TOKEN not in shown and FRONTDOOR_SECRET not in shown and "[redacted]" in shown
    call_ok(session, "finish", {"summary": f"done {FAKE_TOKEN} {FRONTDOOR_URL}"})
    assert [c[0] for c in singleaccess(org)] == ["ts-staff"] and org.token_fetches == {"ts-staff": 1}
    for file in (tmp_path / "run").rglob("*"):
        if file.is_file() and file.suffix != ".png":
            content = file.read_text(encoding="utf-8")
            assert FAKE_TOKEN not in content and FRONTDOOR_SECRET not in content and "frontdoor.jsp?otp" not in content, file.name


def test_the_adjust_of_approved_timecards_opens_the_org_through_the_shared_connector(tmp_path):
    org = PsaOrg([timecard(A3, "Approved")], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))
    assert session.browser.adjusted_in == "en_US:en_CA"
    # the adjust's opening, its reload (drops the page's Unsaved copy), then the run's
    assert [c[0] for c in singleaccess(org)] == ["ts-staff"] * 3
    assert org.token_fetches == {"ts-staff": 1, "ts-manager": 1}
    call_ok(session, "finish", {"summary": "s"})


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
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(server_module, "salesforce", lambda opts: server_module.SalesforceRun(
        "https://example.my.salesforce.com/lightning/page/home",
        Org.from_instance_url("https://example.my.salesforce.com"), lambda: "", connect, (ROLE, MANAGER), ROLE,
        (ROLE, MANAGER)))
    monkeypatch.setattr(server_module, "passes_for", lambda opts, sf: passes(org, opts.lang, connect=connect))

    class Stub(FakeBrowser):
        def __init__(self, *a, **kw):
            super().__init__(org)

        async def start(self):
            raise SetupError("Chromium is not installed")

    monkeypatch.setattr(server_module, "BrowserSession", Stub)
    async def scenario():  # checked inside the loop: asyncio.run's executor shutdown would join the thread anyway
        result = await Explorer().start_run("--role staff --lang fr:fr_CA")
        return result, list(started)

    result, seen = run(scenario())
    assert result.is_error and "Chromium is not installed" in result.content[0].text
    assert seen == ["tokens"]  # the thread was joined before the error came out
    assert org.token_fetches == {"ts-staff": 1, "ts-manager": 1} and org.pair == Pair("de", "de_DE")


def test_start_run_and_next_pass_events_carry_the_timing_parts(tmp_path):
    org = PsaOrg([timecard(A3, "Approved")], language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))  # the Approved adjust opens the org and reloads it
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
        task = asyncio.create_task(session.start("--role staff"))
        await asyncio.to_thread(running.wait, 10)
        asyncio.get_running_loop().call_later(0.3, release.set)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return list(finished)

    assert run(scenario()) == [ROLE.alias]


def test_a_missing_sf_cli_is_run_not_started_with_the_install_command(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "run.yaml").write_text(
        "instance_url: https://example--test.sandbox.my.salesforce.com\n"
        "roles: {staff: {username: staff@example.com.test}}\n", encoding="utf-8")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    explorer = Explorer()
    result = run(explorer.start_run("--role staff"))
    assert result.is_error and "/i18n-setup" in result.content[0].text
    assert str(tmp_path / "data") in result.content[0].text and explorer.session is None


# --- the language after a stop, a later call and a cancellation (review 38) ------------------------------

def test_a_switch_after_a_restore_is_restored_again():
    org = PsaOrg(language="de", locale="de_DE")
    p = passes(org)
    p.begin()
    assert p.restore() == "language restored to de:de_DE"
    p.next_pass()  # a call after the restore: the user is switched again
    assert org.pair == Pair("fr", "fr_CA") and p.restored is None
    assert p.restore() == "language restored to de:de_DE" and org.pair == Pair("de", "de_DE")


def test_a_next_pass_after_record_agent_is_restored_when_the_run_closes(tmp_path):
    """record_agent restores at once but leaves the session open (a resumed agent may call again): a later
    next_pass switches the user to the target, and the close must put the language back once more."""
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))
    explorer = Explorer()
    explorer.session = session
    run(explorer.record_agent({}))
    assert org.pair == Pair("de", "de_DE")
    call_ok(session, "next_pass", {})
    assert org.pair == Pair("fr", "fr_CA")
    run(explorer.close())
    assert org.pair == Pair("de", "de_DE") and explorer.unrestored is None
    assert json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["run"]["language_restored"] is True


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
        waited = await cancel_when(entered, release, asyncio.create_task(session.start("--role staff --lang fr:fr_CA")))
        await session.close()  # what Explorer.start_run does on every way out of a start
        return waited

    assert run(scenario()) is True
    assert org.pair == Pair("de", "de_DE") and session.passes.restored is True


def test_cancelling_next_pass_during_the_language_switch_waits_for_it_and_the_close_restores(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)

    async def scenario():
        await session.start("--role staff --lang fr:fr_CA")
        entered, release = gated(org, writes_before=len(org.updates))
        waited = await cancel_when(entered, release, asyncio.create_task(session.call("next_pass", {})))
        await session.close()
        return waited

    assert run(scenario()) is True
    assert org.pair == Pair("de", "de_DE") and session.passes.restored is True


def write_run_config(folder, instance_url):
    (folder / "config").mkdir()
    (folder / "config" / "run.yaml").write_text(
        f"instance_url: '{instance_url}'\nroles: {{staff: {{username: staff@example.com.test}}}}\n", encoding="utf-8")


def test_a_run_config_error_never_shows_a_token(tmp_path, monkeypatch):
    """The config's own words come back to the agent: an instance_url pasted with a login link and a token."""
    write_run_config(tmp_path, f"https://x.sandbox.my.salesforce.com/secur/frontdoor.jsp?otp=OTPSECRET {LOGIN_ACCESS}")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    result = run(Explorer().start_run("--role staff"))
    text = result.content[0].text
    assert result.is_error and "not a sandbox URL" in text and "[redacted]" in text
    assert LOGIN_ACCESS not in text and "OTPSECRET" not in text


def test_a_record_agent_error_never_shows_a_token(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))
    explorer = Explorer()
    explorer.session = session

    def broken(*args):
        raise RuntimeError(f"cannot read the transcript: {FAKE_TOKEN} {LOGIN_ACCESS}")

    monkeypatch.setattr(server_module.observe, "observe", broken)
    result = run(explorer.record_agent({}))
    text = result.content[0].text
    assert result.is_error and "cannot read the transcript" in text
    assert FAKE_TOKEN not in text and LOGIN_ACCESS not in text and org.pair == Pair("de", "de_DE")


def test_a_failed_start_whose_restore_fails_too_says_so_in_both_outputs(tmp_path):
    """The start switched to the baseline for the Approved adjust, the adjust failed, then the restore failed:
    no pass was completed, and the report must still say the language is not back."""
    org = PsaOrg([timecard(A1, "Approved")], language="de", locale="de_DE", fail_update=lambda v: "de_DE" in v)
    session = make_session(tmp_path, org)

    async def broken(ids):
        raise ToolError("error: the page shows 0 Approved rows")

    session.browser.adjust_approved = broken
    with pytest.raises(SetupError):
        run(session.start("--role staff --lang fr:fr_CA"))
    run(session.close())
    assert org.pair == Pair("en_US", "en_CA") and session.passes.restored is False
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    assert (document["run"]["passes"], document["run"]["language_restored"]) == ([], False)
    assert "| User's language | `de:de_DE` · NOT restored: set it back by hand |" in \
        (tmp_path / "run" / "report.md").read_text("utf-8")


def test_a_token_in_a_key_of_an_output_is_redacted_too(tmp_path):
    """observe() keys the transcript's counts by model and effort names: text the run does not control."""
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--role staff --lang fr:fr_CA"))
    assert FAKE_TOKEN not in json.dumps(session._redacted({FAKE_TOKEN: {"model": FAKE_TOKEN}}))
    call_ok(session, "finish", {"summary": "s"})


def stub_explorer(monkeypatch, tmp_path, org, browser=FakeBrowser):
    """An Explorer whose start_run builds its run from the fake org: the run config, the passes (a run with
    --lang) and the browser (`browser`, a FakeBrowser class) are stubs; the runs go to tmp_path."""
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(server_module, "salesforce", lambda opts: server_module.SalesforceRun(
        "https://example.my.salesforce.com/lightning/page/home",
        Org.from_instance_url("https://example.my.salesforce.com"), lambda: ""))
    monkeypatch.setattr(server_module, "passes_for", lambda opts, sf: passes(org, opts.lang) if opts.lang else None)
    monkeypatch.setattr(server_module, "BrowserSession", lambda *a, **kw: browser(org))
    return Explorer()


def test_a_second_start_run_restores_the_language_of_the_run_it_replaces(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    explorer = stub_explorer(monkeypatch, tmp_path, org)

    async def scenario():
        first = await explorer.start_run("--role staff --lang fr:fr_CA")
        assert not first.is_error, first.content[0].text
        await explorer.call("next_pass", {})
        assert org.pair == Pair("fr", "fr_CA")
        second = await explorer.start_run("--role staff")
        await explorer.close()
        return second

    assert not run(scenario()).is_error and org.pair == Pair("de", "de_DE")


def test_a_browser_that_fails_to_close_still_gets_the_language_back_and_the_outputs_written(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))
    call_ok(session, "next_pass", {})

    async def broken():
        raise RuntimeError("the browser is gone")

    session.browser.close = broken
    with pytest.raises(RuntimeError, match="the browser is gone"):
        run(session.close())
    assert org.pair == Pair("de", "de_DE")
    assert json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["run"]["language_restored"] is True


def test_a_start_that_fails_with_an_unexpected_error_restores_and_lets_it_through(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")

    class Crashing(FakeBrowser):
        async def state(self):  # after the switch to the baseline: the language check
            raise RuntimeError("the page crashed")

    explorer = stub_explorer(monkeypatch, tmp_path, org, Crashing)
    with pytest.raises(RuntimeError, match="the page crashed"):
        run(explorer.start_run("--role staff --lang fr:fr_CA"))
    assert org.updates and org.pair == Pair("de", "de_DE") and explorer.session is None


def test_bad_arguments_and_an_unknown_tool_are_error_results():
    bad = run(Explorer().start_run("--role staff --bogus"))
    assert bad.is_error and "unknown option --bogus" in bad.content[0].text
    unknown = run(Explorer().call("nope", {}))
    assert unknown.is_error and "unknown tool nope" in unknown.content[0].text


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
    run(session.start("--role staff"))
    result = run(session.call("fill", args))  # FakeBrowser has no fill: a call to the browser is another error
    assert result.get("is_error") and message in result_text(result), result_text(result)
    call_ok(session, "finish", {"summary": "s"})
