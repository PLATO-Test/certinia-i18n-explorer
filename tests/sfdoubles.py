"""Test doubles for the Salesforce side of a run: the sf CLI (`FakeOrg`, `PsaOrg`), the browser's Adjust
(`Adjuster`), the browser of a session (`FakeBrowser`) and a session wired to them (`make_session`).

They are small state machines, not mocks: a User with a language, the week's timecards, the approval workitems.
Each raises on an sf command it does not know, so a new write in the server fails a test instead of passing.
"""

import asyncio
import json
from pathlib import Path

from certinia_i18n_explorer.browser import Org, redact
from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer.findings import load_schema
from certinia_i18n_explorer.passes import Passes
from certinia_i18n_explorer.session import RunInfo, Session
from certinia_i18n_explorer.sf_auth import Role
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.texts import load_texts

FIXTURE = Path(__file__).parent / "fixtures" / "user_locale_describe.json"
ROLE = Role("staff", "ts-staff", "staff@example.com.test")
USER_ID = "005FAKE0000001"
FAKE_TOKEN = "00DFAKE!fake-access-token"


def describe_result():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]


class FakeOrg:
    """A mocked sf runner with one User record; records every call."""

    def __init__(self, language="en_US", locale="en_CA", username="staff@example.com.test",
                 fail_update=None, ignore_update=False, stale_reads=0):
        self.pair = Pair(language, locale)
        self.username = username
        self.fail_update = fail_update  # a predicate on the update values, or None
        self.ignore_update = ignore_update
        self.stale_reads = stale_reads  # reads after an update that still return the old pair
        self.calls = []

    @property
    def updates(self):
        return [c for c in self.calls if c[:3] == ["data", "update", "record"]]

    def __call__(self, args):
        self.calls.append(args)
        assert args[-3:] == ["--target-org", ROLE.alias, "--json"]
        if args[:2] == ["org", "display"]:
            return 0, {"result": {"username": self.username, "accessToken": FAKE_TOKEN}}
        if args[:2] == ["sobject", "describe"]:
            return 0, {"result": describe_result()}
        if args[:2] == ["data", "query"]:
            soql = args[args.index("--query") + 1]
            if "SELECT Id, Username" in soql:
                return 0, {"result": {"records": [{"Id": USER_ID, "Username": self.username}]}}
            assert f"Id = '{USER_ID}'" in soql
            if self.stale_reads and self.updates:
                self.stale_reads -= 1
                return 0, {"result": {"records": [{"LanguageLocaleKey": "xx", "LocaleSidKey": "xx_XX"}]}}
            return 0, {"result": {"records": [{"LanguageLocaleKey": self.pair.language,
                                               "LocaleSidKey": self.pair.locale}]}}
        if args[:3] == ["data", "update", "record"]:
            assert args[args.index("--sobject") + 1] == "User"
            assert args[args.index("--record-id") + 1] == USER_ID
            values = args[args.index("--values") + 1]
            if self.fail_update and self.fail_update(values):
                return 1, {"name": "SfError", "message": "INVALID_FIELD: boom\nstack"}
            if not self.ignore_update:
                kv = dict(v.split("=", 1) for v in values.split())
                self.pair = Pair(kv["LanguageLocaleKey"], kv["LocaleSidKey"])
            return 0, {"result": {"id": USER_ID, "success": True}}
        raise AssertionError(f"unexpected call {args}")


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
                 manager_logged_in=True, reject_effect="rejected", **kw):
        super().__init__(**kw)
        self.timecards = list(timecards)
        self.contacts = contacts
        self.fail_delete = fail_delete
        self.manager = manager  # the Username of staff's User.Manager
        self.manager_alias_user = manager_alias_user or MANAGER.username
        self.workitem_status, self.workitem_actor, self.workitems = workitem_status, workitem_actor, workitems
        self.reject_ok = reject_ok
        # what a Reject the API answers with success does to the header: "rejected" (Rejected, not Submitted),
        # "none" (still Submitted), "flag" (Rejected with Submitted still true), "gone" (no header any more)
        self.reject_effect = reject_effect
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
            if self.reject_effect == "gone":
                self.timecards.remove(target)
            elif self.reject_effect != "none":
                target["pse__Status__c"], target["pse__Submitted__c"] = "Rejected", self.reject_effect == "flag"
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


def make_session(tmp_path, org, target="fr:fr_CA", shows=None, limits=None):
    info = RunInfo(run_id="run", base_url="https://example.my.salesforce.com/lightning/page/home",
                   plugin_version="0", preset="default", model_configured="m", effort_configured="high",
                   run_dir=tmp_path / "run", display_dir="run", role="staff")
    browser = FakeBrowser(org, shows)
    return Session(info=info, texts=load_texts(), limits=limits or Limits(), browser=browser, schema=load_schema(),
                   passes=passes(org, target))


def run(coro):
    return asyncio.run(coro)


def result_text(result):
    """The text of a Session.call result (a dict; Explorer.call returns a CallToolResult: helpers.text_of)."""
    return "\n".join(b["text"] for b in result["content"] if b["type"] == "text")


def call_ok(session, tool, args):
    """Session.call that must succeed: Session.call turns any exception into an error result, and a refusal
    is not an error, so a step whose result nobody reads would hide either. Returns the result's text."""
    result = run(session.call(tool, args))
    text = result_text(result)
    assert not result.get("is_error") and not text.startswith(("refused", "invalid")), (tool, text)
    return text
