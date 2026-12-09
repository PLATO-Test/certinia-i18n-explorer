"""The two passes of a Salesforce run: --lang, the cleanup, next_pass, checkpoint and the restore.

The sf CLI is a mock (a User with a language, a Contact, timecard headers); the browser is a stub.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import Org, SetupError, ToolError, redact
from certinia_i18n_explorer.findings import load_schema
from certinia_i18n_explorer.options import OptionsError, parse
from certinia_i18n_explorer.passes import PassError, PassRecord, Passes, browser_locale, lang_matches
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.session import RunInfo, Session
from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer.sf_auth import Role
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.texts import load_texts
from test_sf_lang import FAKE_TOKEN, ROLE, USER_ID, FakeOrg

CONTACT_ID = "003FAKE0000001"
MANAGER = Role("manager", "ts-manager", "manager@example.com.test")
MANAGER_ID = "005FAKE0000002"
OTHER_ID = "005FAKE0000003"
WORKITEM = "04iFAKE00000001"


def timecard(record_id, status="Saved"):
    return {"Id": record_id, "pse__Status__c": status, "pse__Submitted__c": status in ("Submitted", "Approved")}


class PsaOrg(FakeOrg):
    """FakeOrg plus the resource Contact, the week's timecard headers (Id, status, Submitted), the delete,
    the Manager, the approval workitems and the manager's alias (user lookup and the REST Reject)."""

    def __init__(self, timecards=(), contacts=1, fail_delete=None, manager=MANAGER.username, manager_alias_user=None,
                 workitem_status="Pending", workitem_actor=MANAGER_ID, workitems=None, reject_ok=True,
                 manager_logged_in=True, **kw):
        super().__init__(**kw)
        self.timecards = list(timecards)
        self.contacts = contacts
        self.fail_delete = fail_delete
        self.manager = manager  # the Username of staff's User.Manager
        self.manager_alias_user = manager_alias_user or MANAGER.username
        self.workitem_status, self.workitem_actor, self.workitems = workitem_status, workitem_actor, workitems
        self.reject_ok = reject_ok
        self.manager_logged_in = manager_logged_in
        self.deleted, self.rejects, self.log = [], [], []

    def _manager_call(self, args):
        assert args[-3:] == ["--target-org", MANAGER.alias, "--json"]
        self.calls.append(args)
        self.log.append("manager:" + " ".join(args[:2]))
        if not self.manager_logged_in:
            return 1, {"name": "NamedOrgNotFoundError", "message": "No authorization information found"}
        if args[:2] == ["org", "display"]:
            return 0, {"result": {"username": self.manager_alias_user}}
        if args[:2] == ["data", "query"]:
            return 0, {"result": {"records": [{"Id": MANAGER_ID, "Username": self.manager_alias_user}]}}
        if args[:3] == ["api", "request", "rest"]:
            assert args[3] == "/services/data/v68.0/process/approvals/" and args[args.index("--method") + 1] == "POST"
            body_arg = args[args.index("--body") + 1]
            assert body_arg.startswith("@")
            body = json.loads(open(body_arg[1:], encoding="utf-8").read())  # the file exists during the call
            request = body["requests"][0]
            assert request["actionType"] == "Reject" and request["comments"]
            self.rejects.append(request["contextId"])
            if not self.reject_ok:
                return 0, {"result": {"statusCode": 400, "headers": {"x": "secret"}, "body": [{"success": False}]}}
            target = next(t for t in self.timecards if t.get("_workitem", WORKITEM) == request["contextId"])
            target["pse__Status__c"], target["pse__Submitted__c"] = "Rejected", False
            return 0, {"result": {"statusCode": 200, "headers": {"x": "secret"},
                                  "body": [{"success": True, "instanceStatus": "Rejected"}]}}
        raise AssertionError(f"unexpected manager call {args}")

    def __call__(self, args):
        if args[-2:-1] == [MANAGER.alias]:
            return self._manager_call(args)
        if args[:2] == ["data", "query"]:
            soql = args[args.index("--query") + 1]
            if "FROM Contact" in soql:
                assert f"pse__Salesforce_User__c = '{USER_ID}'" in soql
                self.calls.append(args)
                return 0, {"result": {"records": [{"Id": CONTACT_ID}] * self.contacts}}
            if "FROM pse__Timecard_Header__c" in soql:
                assert f"pse__Resource__c = '{CONTACT_ID}'" in soql
                assert "pse__Start_Date__c <= TODAY AND pse__End_Date__c >= TODAY" in soql
                self.calls.append(args)
                self.log.append("scan")
                return 0, {"result": {"records": [{k: v for k, v in t.items() if not k.startswith("_")}
                                                  for t in self.timecards]}}
            if "FROM User WHERE Id" in soql and "Manager.Username" in soql:
                self.calls.append(args)
                manager = ({"Username": self.manager} if self.manager else None)
                return 0, {"result": {"records": [{"ManagerId": MANAGER_ID if self.manager else None,
                                                   "Manager": manager}]}}
            if "FROM ProcessInstanceWorkitem" in soql:
                self.calls.append(args)
                self.log.append("workitems")
                rows = [{"Id": t.get("_workitem", WORKITEM), "ActorId": self.workitem_actor,
                         "ProcessInstance": {"Status": self.workitem_status, "TargetObjectId": t["Id"]}}
                        for t in self.timecards if t["pse__Status__c"] == "Submitted"]
                return 0, {"result": {"records": rows if self.workitems is None else self.workitems}}
        if args[:3] == ["data", "delete", "record"]:
            self.calls.append(args)
            assert args[args.index("--sobject") + 1] == "pse__Timecard_Header__c"
            record_id = args[args.index("--record-id") + 1]
            if self.fail_delete == record_id:
                return 1, {"name": "SfError", "message": "ENTITY_IS_LOCKED"}
            self.log.append(f"delete:{record_id}")
            self.deleted.append(record_id)
            self.timecards = [t for t in self.timecards if t["Id"] != record_id]
            return 0, {"result": {"id": record_id, "success": True}}
        return super().__call__(args)

    @property
    def writes(self):
        return [c for c in self.calls if c[:2] in (["data", "update"], ["data", "delete"])
                or c[:3] == ["api", "request", "rest"]]


class Adjuster:
    """The injected adjust: records its calls, and cancels the Approved timecards like the page would."""

    def __init__(self, org, cancel=True):
        self.org, self.cancel, self.calls = org, cancel, []

    def __call__(self, ids):
        self.calls.append((list(ids), str(self.org.pair)))  # the user's language when it ran
        self.org.log.append("adjust")
        if self.cancel:
            for t in self.org.timecards:
                if t["Id"] in ids:
                    t["pse__Status__c"], t["pse__Submitted__c"] = "Canceled", False
        return list(ids)


def passes(org, target="fr:fr_CA", adjust=None, roles=(ROLE, MANAGER)):
    return Passes(ROLE, org, "https://example.my.salesforce.com", target, roles=roles, adjust=adjust)


# --- --lang ---------------------------------------------------------------------------------

def test_the_lang_option():
    assert parse("--role staff --lang fr:fr_CA").lang == "fr:fr_CA"
    assert parse("--role staff --lang fr").lang == "fr:fr_CA"  # the default locale of languages.yaml
    assert parse("--role staff").lang is None


@pytest.mark.parametrize("arguments, message", [
    ("https://site.example --lang fr:fr_CA", "--lang needs --role"),
    ("--role staff --lang xx:xx_XX", "not in languages.yaml"),
    ("--role staff --lang en_US", "baseline"),
    ("--role staff --lang :fr_CA", "expected <language>"),
])
def test_invalid_lang_options(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments)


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
    assert [c[:3] for c in org.writes if c[:2] == ["data", "delete"]] == [["data", "delete", "record"]] * 2
    assert not any(c[:3] == ["api", "request", "rest"] for c in org.calls)  # no manager call, no workitem read
    assert not any("ProcessInstanceWorkitem" in " ".join(c) for c in org.calls)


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
    assert log.index("workitems") < log.index(f"delete:{A1}") < log.index("manager:api request")
    assert log.index("manager:api request") < log.index("scan", log.index("manager:api request")) < log.index(f"delete:{A2}")
    assert any("--target-org" in c and c[c.index("--target-org") + 1] == "ts-manager" for c in org.calls)


@pytest.mark.parametrize("org_args, message", [
    ({"workitem_actor": OTHER_ID}, "not Pending for the Manager"),
    ({"workitem_status": "Removed"}, "not Pending for the Manager"),
    ({"workitems": []}, "has 0 approval workitems"),
    ({"workitems": [{"Id": WORKITEM, "ActorId": MANAGER_ID, "ProcessInstance": {"Status": "Pending", "TargetObjectId": A2}}] * 2},
     "has 2 approval workitems"),
    ({"manager": None}, "has no Manager"),
    ({"manager": "someone@else.test"}, "not a role of the run config"),
    ({"manager_alias_user": "other@example.com.test"}, "is other@example.com.test, expected"),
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


def test_the_managers_sf_failure_is_a_pass_error_with_the_fix():
    org = PsaOrg([timecard(A2, "Submitted")], manager_logged_in=False)
    with pytest.raises(PassError, match=r"manager.*fix: .*org login web"):
        passes(org).begin()
    assert org.writes == []


def test_a_reject_that_is_not_accepted_deletes_nothing_more_and_hides_the_headers():
    org = PsaOrg([timecard(A1), timecard(A2, "Submitted")], reject_ok=False)
    with pytest.raises(PassError) as caught:
        passes(org).begin()
    assert "not accepted" in str(caught.value) and f"deleted {A1}" in str(caught.value)
    assert "secret" not in str(caught.value)
    assert [t["Id"] for t in org.timecards] == [A2]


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
    first_write = next(i for i, c in enumerate(org.calls) if c[:2] in (["data", "update"], ["data", "delete"]))
    assert any("FROM pse__Timecard_Header__c" in " ".join(c) for c in org.calls[:first_write])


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
    assert "could not restore" in p.restore() and p.restored is False and "set it back by hand" in p.restore_error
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

class FakePage:
    url = "https://example.lightning.force.com/lightning/page/home"


FRONTDOOR_SECRET = "otpFAKE0123456789"  # a one-time login token the browser knows (BrowserSession._secrets)
FRONTDOOR_URL = f"https://example.my.salesforce.com/secur/frontdoor.jsp?otp={FRONTDOOR_SECRET}&startURL=%2F"


class FakeBrowser:
    """The parts of BrowserSession a Salesforce run uses; the page's language follows the user's."""

    def __init__(self, org, shows=None):
        self.sf = org
        self.shows = shows  # the html lang to show whatever the user's language is
        self.org = Org.from_instance_url("https://example.my.salesforce.com")
        self.page = FakePage()
        self.origin = self.org.origin
        self.settle_cap_s = 30
        self.blocked_navigations, self.native_dialogs = [], []
        self.opened = 0
        self.locales = []  # the browser locale at each open_org
        self.locale = "en-US"
        self.closed = False

    async def start(self):
        pass

    async def close(self):
        self.closed = True

    def info(self):
        return {"name": "chromium", "version": "1", "playwright_version": "1", "mode": "headless",
                "viewport": {"width": 1, "height": 1}}

    async def set_locale(self, locale):
        self.locale = locale

    async def open_org(self):
        self.opened += 1
        self.locales.append(self.locale)
        return self.page.url, "Home"

    async def adjust_approved(self, ids):
        """The page's Adjust: cancels the Approved timecards in the mocked org."""
        self.adjusted_in = str(self.sf.pair)
        for t in self.sf.timecards:
            if t["Id"] in ids:
                t["pse__Status__c"], t["pse__Submitted__c"] = "Canceled", False
        return list(ids)

    async def state(self):
        language = self.shows or self.sf.pair.language
        return {"url": self.page.url, "path": "/lightning/page/home", "lang": language, "dialog_open": False,
                "dialogs": [], "forms": 0, "testids": []}

    async def take_toasts(self):
        return []

    def take_settle(self):
        return None

    def redact(self, text):
        return redact(text, (FRONTDOOR_SECRET,))

    async def read_page(self, cap):  # the page shows a login link: its token must not reach an output
        return f"page text in {(await self.state())['lang']}\nlink {FRONTDOOR_URL}"

    async def screenshot(self, full_page, path):
        path.write_bytes(b"png")
        return b"png", False


def make_session(tmp_path, org, target="fr:fr_CA", shows=None):
    info = RunInfo(run_id="run", base_url="https://example.my.salesforce.com/lightning/page/home",
                   plugin_version="0", preset="default", model_configured="m", effort_configured="high",
                   run_dir=tmp_path / "run", display_dir="run", role="staff")
    browser = FakeBrowser(org, shows)
    return Session(info=info, texts=load_texts(), limits=Limits(), browser=browser, schema=load_schema(),
                   passes=passes(org, target))


def run(coro):
    return asyncio.run(coro)


def text_of(result):
    return "\n".join(b["text"] for b in result["content"] if b["type"] == "text")


async def two_passes(session):
    await session.start("--role staff --lang fr:fr_CA")
    first = await session.call("checkpoint", {"name": "timecard-empty"})
    second = await session.call("next_pass", {})
    ref = await session.call("checkpoint", {"name": "timecard-empty"})
    none = await session.call("checkpoint", {"name": "only-in-two"})
    return first, second, ref, none


def test_a_run_with_two_passes(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    first, second, ref, none = run(two_passes(session))
    assert "pass 1 of 2 (en_US:en_CA)" in text_of(first) and "reference" not in text_of(first)
    assert "pass 2 of 2" in text_of(second) and "fr:fr_CA" in text_of(second) and "timecard-empty" in text_of(second)
    assert "reference from pass 1" in text_of(ref) and "page text in en_US" in text_of(ref)
    assert "no reference" in text_of(none) and not none.get("is_error")
    again = run(session.call("next_pass", {}))
    assert "already called" in text_of(again)
    assert session.browser.opened == 2  # a fresh frontdoor URL for each pass
    assert session.browser.locales == ["en-US", "fr-CA"]  # Accept-Language: the baseline, then the target
    assert (tmp_path / "run" / "screenshots" / "checkpoint-p1-timecard-empty.png").is_file()
    assert (tmp_path / "run" / "checkpoints" / "p2-timecard-empty.txt").is_file()

    # trajectory and outputs say which pass each action belongs to
    events = [json.loads(line) for line in (tmp_path / "run" / "trajectory.jsonl").read_text("utf-8").splitlines()]
    assert [(e["tool"], e["pass"], e["pass_lang"]) for e in events if e["tool"] in ("start_run", "checkpoint", "next_pass")] \
        == [("start_run", 1, "en_US:en_CA"), ("checkpoint", 1, "en_US:en_CA"), ("next_pass", 2, "fr:fr_CA"),
            ("checkpoint", 2, "fr:fr_CA"), ("checkpoint", 2, "fr:fr_CA"), ("next_pass", 2, "fr:fr_CA")]

    finding = {"category": "missing_translation", "severity": "low", "locale": "target", "target_url": session.browser.page.url,
               "en_url": None, "element": None, "target_text": "Save", "en_text": None, "suggested_fix": None,
               "description": f"d {FRONTDOOR_URL} {FRONTDOOR_SECRET}", "checkpoint": "timecard-empty"}
    assert "recorded" in text_of(run(session.call("report_finding", finding)))
    bad = text_of(run(session.call("report_finding", dict(finding, checkpoint="nope"))))
    assert "not a checkpoint of this pass" in bad and "timecard-empty" in bad
    result = text_of(run(session.call("finish", {"summary": "done"})))
    assert "language restored to de:de_DE" in result and org.pair == Pair("de", "de_DE")
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    f = document["findings"][0]
    assert (f["pass"], f["pass_lang"], f["checkpoint"]) == (2, "fr:fr_CA", "timecard-empty")
    assert document["run"]["language_original"] == "de:de_DE" and document["run"]["language_restored"] is True
    assert [(p["pass"], p["browser_locale"]) for p in document["run"]["passes"]] == [(1, "en-US"), (2, "fr-CA")]
    assert [(e["tool"], e["browser_locale"]) for e in events if e["tool"] in ("start_run", "next_pass")] \
        == [("start_run", "en-US"), ("next_pass", "fr-CA"), ("next_pass", "fr-CA")]
    assert [(p["pass"], p["pass_lang"], p["checkpoints"]) for p in document["run"]["passes"]] == [
        (1, "en_US:en_CA", ["timecard-empty"]), (2, "fr:fr_CA", ["timecard-empty", "only-in-two"])]
    report = (tmp_path / "run" / "report.md").read_text("utf-8")
    assert "| Pass 1 | `en_US:en_CA` · browser locale `en-US` ·" in report
    assert "| Pass 2 | `fr:fr_CA` · browser locale `fr-CA` · 2 checkpoints" in report and "restored" in report
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-empty`" in report
    assert_no_secrets(tmp_path / "run")


SECRETS = (FAKE_TOKEN, "secret", "SECRET-TOKEN", FRONTDOOR_SECRET, "frontdoor.jsp?otp")


def assert_no_secrets(run_dir):
    """No token in any output file of a run: the sf access token, the Reject's headers, the Aura token and
    the frontdoor URL's one-time token."""
    files = [f for f in run_dir.rglob("*") if f.is_file() and f.suffix != ".png"]
    assert {f.name for f in files} >= {"findings.json", "report.md", "trajectory.jsonl", "p1-timecard-empty.txt"}
    for file in files:
        content = file.read_text(encoding="utf-8")
        for secret in SECRETS:
            assert secret not in content, (file.name, secret)


def test_the_tools_are_refused_without_passes(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org)
    session.passes = None
    run(session.start("--role staff"))
    for tool, args in (("checkpoint", {"name": "x"}), ("next_pass", {})):
        result = run(session.call(tool, args))
        assert "no passes" in text_of(result)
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
    assert result.get("is_error") and "not in the pass's language" in text_of(result)
    run(session.close())
    assert org.pair == Pair("de", "de_DE")


def test_a_blocked_week_refuses_next_pass_and_the_run_goes_on(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    org.timecards = [timecard("a0X000000000009", "Draft")]
    result = run(session.call("next_pass", {}))
    assert "does not handle" in text_of(result) and org.pair == Pair("en_US", "en_CA")
    run(session.close())
    assert org.pair == Pair("de", "de_DE")


def test_a_failed_restore_reaches_the_agent_and_blocks_the_next_run(tmp_path, monkeypatch):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    org.fail_update = lambda values: True
    result = text_of(run(session.call("finish", {"summary": "s"})))
    assert "could not restore" in result and "set it back by hand" in result
    explorer = Explorer()
    explorer.session = session
    run(explorer.close())
    assert explorer.unrestored and "de:de_DE" in explorer.unrestored
    monkeypatch.setattr(server_module, "salesforce", lambda opts: ("https://x.my.salesforce.com/", None, None))
    monkeypatch.setattr(server_module, "passes_for", lambda opts: None)
    refused = run(explorer.start_run("--role staff --lang fr:fr_CA"))
    assert refused.is_error and "could not restore" in refused.content[0].text


def test_a_blocked_start_closes_the_session_and_restores(tmp_path, monkeypatch):
    """A SetupError at the start (here: a blocked week) is an error result, with the language untouched."""
    org = PsaOrg([timecard("a0X000000000001", "Draft")], language="de", locale="de_DE")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(server_module, "salesforce",
                        lambda opts: ("https://example.my.salesforce.com/lightning/page/home",
                                      Org.from_instance_url("https://example.my.salesforce.com"), lambda: ""))
    monkeypatch.setattr(server_module, "passes_for", lambda opts: passes(org, opts.lang))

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
    run(session.call("checkpoint", {"name": "home"}))  # a pass 1 screenshot of this very page
    run(session.call("next_pass", {}))
    finding = {"category": "missing_translation", "severity": "low", "locale": "target", "target_url": session.browser.page.url,
               "en_url": None, "element": None, "target_text": "Save", "en_text": None, "suggested_fix": None,
               "description": "d"}
    run(session.call("report_finding", finding))
    assert not any("-p1-" in e for e in session.store.findings[0]["evidence"])
    run(session.call("checkpoint", {"name": "home"}))
    run(session.call("report_finding", dict(finding, target_text="Cancel")))
    assert "checkpoint-p2-home.png" in " ".join(session.store.findings[1]["evidence"])


def test_an_english_finding_in_pass_two_names_its_pass_one_checkpoint(tmp_path):
    """Run 20261208-105117: in pass 2 the agent saw an English problem at a state it checkpointed only in
    pass 1 (submit-dialog), and report_finding refused the name."""
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--role staff --lang fr:fr_CA"))
    run(session.call("checkpoint", {"name": "home"}))
    run(session.call("checkpoint", {"name": "submit-dialog"}))
    run(session.call("next_pass", {}))
    run(session.call("checkpoint", {"name": "home"}))
    url = session.browser.page.url
    english = {"category": "plural", "severity": "low", "locale": "en", "target_url": None, "en_url": url,
               "element": None, "target_text": None, "en_text": "1 Saved timecards", "suggested_fix": None,
               "description": "d", "checkpoint": "submit-dialog"}
    french = dict(english, locale="target", target_url=url, en_url=None, target_text="1 cartes", en_text=None)
    assert "recorded (finding 1)" in text_of(run(session.call("report_finding", english)))
    assert "recorded (finding 2)" in text_of(run(session.call("report_finding", dict(english, checkpoint="home"))))
    assert "recorded (finding 3)" in text_of(run(session.call("report_finding", dict(english, checkpoint=None))))
    refused = text_of(run(session.call("report_finding", french)))  # a French finding: its own pass only
    assert "'submit-dialog' is not a checkpoint of this pass (checkpoints: home)" in refused, refused
    assert "recorded (finding 4)" in text_of(run(session.call("report_finding", dict(french, checkpoint="home"))))
    run(session.call("finish", {"summary": "done"}))

    findings = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["findings"]
    assert [(f["pass"], f["checkpoint"], f["checkpoint_pass"]) for f in findings] == [
        (2, "submit-dialog", 1), (2, "home", 1), (2, None, None), (2, "home", 2)]
    # the evidence of an English finding is from the English pass: the checkpoint's own screenshot
    assert findings[0]["evidence"][0] == "screenshots/checkpoint-p1-submit-dialog.png"
    assert findings[1]["evidence"][0] == "screenshots/checkpoint-p1-home.png"
    assert all("-p2-" not in e for e in findings[2]["evidence"])
    assert findings[3]["evidence"][0] == "screenshots/checkpoint-p2-home.png"
    report = (tmp_path / "run" / "report.md").read_text("utf-8")
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `submit-dialog` (pass 1)" in report
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `home`\n" in report


def test_in_pass_two_an_english_finding_cannot_name_a_checkpoint_of_pass_two_only(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--role staff --lang fr:fr_CA"))
    run(session.call("next_pass", {}))
    run(session.call("checkpoint", {"name": "only-in-two"}))
    finding = {"category": "plural", "severity": "low", "locale": "en", "target_url": None,
               "en_url": session.browser.page.url, "element": None, "target_text": None, "en_text": "x",
               "suggested_fix": None, "description": "d", "checkpoint": "only-in-two"}
    text = text_of(run(session.call("report_finding", finding)))
    assert "is not a checkpoint of pass 1 (a finding with locale en names a checkpoint of the English pass)" \
        " (checkpoints: none)" in text, text


@pytest.mark.parametrize("arguments", [{}, {"agent_type": "certinia-i18n-explorer:explorer",
                                            "agent_transcript_path": "does-not-exist.jsonl"}])
def test_record_agent_restores_the_language_whatever_it_can_read(tmp_path, arguments):
    """The agent stopped without finish: the hook's call is the only signal, even when nothing can be recorded."""
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("x"))
    run(session.call("next_pass", {}))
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
    second = text_of(run(session.call("next_pass", {})))
    assert "1 Approved adjusted to Canceled" in second and session.browser.adjusted_in == "en_US:en_CA"
    assert org.pair == Pair("fr", "fr_CA")
    run(session.call("finish", {"summary": "s"}))
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    first = document["run"]["passes"][0]
    assert (first["deleted_timecards"], first["rejected_timecards"], first["adjusted_timecards"],
            first["canceled_timecards"]) == ([A1, A2], [A2], [A3], [A4])
    report = (tmp_path / "run" / "report.md").read_text("utf-8")
    assert "2 timecards deleted, 1 of them rejected first, 1 adjusted to Canceled, 1 Canceled left before it" in report
    events = [json.loads(line) for line in (tmp_path / "run" / "trajectory.jsonl").read_text("utf-8").splitlines()]
    assert events[0]["cleanup"] == {"pass": 1, "deleted": [A1, A2], "rejected": [A2], "adjusted": [A3],
                                    "canceled": [A4]}
    assert org.pair == Pair("de", "de_DE")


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
