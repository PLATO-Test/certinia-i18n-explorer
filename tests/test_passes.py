"""The two passes of a Salesforce run, without a session: the cleanup (the scan, the deletes, the Reject, the Approved
adjust), the language switch and its checks, next_pass, checkpoint names and the restore (passes.Passes).

The Salesforce org is a fake (tests/sfdoubles.py: a User with a language, a Contact, timecard headers, the REST
API and the sf CLI's token fetch); the browser is a stub.
"""

from types import SimpleNamespace

import pytest

from certinia_i18n_explorer.passes import PassError, PassRecord, browser_locale, lang_matches
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.sf_rest import Response
from sfdoubles import (A1, A2, A3, A5, FAKE_TOKEN, MANAGER, MANAGER_ID, MANAGER_TOKEN, OTHER_ID, ROLE, WORKITEM,
                       Adjuster, PsaOrg, passes, timecard)


# --- the language check -------------------------------------------------------------------

@pytest.mark.parametrize("html, ok", [("fr", True), ("fr-CA", True), ("en-US", False), (None, False), ("", False)])
def test_the_browser_language_check(html, ok):
    assert lang_matches(Pair("fr", "fr_CA"), html) is ok


# --- the cleanup ----------------------------------------------------------------------------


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


@pytest.mark.parametrize("answer, status", [({"reject_status": "Pending"}, "Pending"),
                                            ({"reject_success": False}, "Rejected")])
def test_a_reject_the_api_answers_without_rejecting_deletes_nothing_more(answer, status):
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], **answer)
    with pytest.raises(PassError, match=rf"Reject of workitem {WORKITEM} was not accepted \(instanceStatus {status}\)"):
        passes(org).begin()
    assert org.deleted == [A1] and [t["Id"] for t in org.timecards] == [A2]


def test_a_scan_row_that_is_not_a_record_id_means_no_write_at_all():
    org = PsaOrg([timecard(A1), timecard("a0X0' OR Id != '")], language="de", locale="de_DE")
    with pytest.raises(PassError, match="which is not a record Id; nothing was written"):
        passes(org).begin()
    assert org.writes == [] and org.pair == Pair("de", "de_DE")


def test_unknown_status_stops_before_any_write():
    org = PsaOrg([timecard(A1), timecard(A2, "Draft")])
    p = passes(org)
    with pytest.raises(PassError, match=rf"{A2} \(Draft\).*nothing was written"):
        p.begin()
    assert org.writes == [] and org.pair == Pair("en_US", "en_CA")
    assert p.restore() and org.writes == []  # nothing to put back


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


def test_a_restore_never_raises_whatever_goes_wrong():
    p = passes(PsaOrg(language="de", locale="de_DE"))
    p.begin()

    def broken():
        raise RuntimeError("not a LangError")

    p.switcher.restore = broken
    assert "could not restore staff to de:de_DE: not a LangError" in p.restore() and p.restored is False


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


@pytest.mark.parametrize("pair, expected", [
    (Pair("en_US", "en_CA"), "en-US"), (Pair("fr", "fr_CA"), "fr-CA"), (Pair("de", "de_DE"), "de-DE"),
    (Pair("zh_CN", "zh_CN"), "zh-CN"), (Pair("pt_BR", "pt_BR"), "pt-BR")])
def test_the_browser_locale_of_a_pass(pair, expected):
    assert browser_locale(pair) == expected


# --- the language after a restore ----------------------------------------------------------------------

def test_a_switch_after_a_restore_is_restored_again():
    org = PsaOrg(language="de", locale="de_DE")
    p = passes(org)
    p.begin()
    assert p.restore() == "language restored to de:de_DE"
    p.next_pass()  # a call after the restore: the user is switched again
    assert org.pair == Pair("fr", "fr_CA") and p.restored is None
    assert p.restore() == "language restored to de:de_DE" and org.pair == Pair("de", "de_DE")
