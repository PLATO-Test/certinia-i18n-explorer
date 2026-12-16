"""Test doubles for the Salesforce side of a run: the fake org (`FakeOrg`, `PsaOrg`), the browser's Adjust
(`Adjuster`), the browser of a session (`FakeBrowser`) and a session wired to them (`make_session`).

The org is a small state machine, not a mock: a User with a language, the week's timecards, the approval
workitems. It has the two entrances the server uses: `org.sf(args)` is the sf CLI runner (only the token
fetch), `org.http(request)` is the REST transport. The token decides the role, and every request a role may not
make, every unknown request and every request that breaks a rule (a wrong field, a wrong predicate) is refused:
it is appended to `org.unexpected` and raises AssertionError. A dead token is not refused: it gets a 401. The
refusals are checked by the autouse fixture in conftest.py at teardown (`refused_requests`), even where the code under
test catches the exception.
"""

import asyncio
import json
from pathlib import Path
from urllib.parse import parse_qs

from certinia_i18n_explorer.browser import Org, redact
from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer.findings import load_schema
from certinia_i18n_explorer.passes import Passes
from certinia_i18n_explorer.session import RunInfo, Session
from certinia_i18n_explorer.sf_auth import Role
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.sf_rest import DATA, Connector, Response, cli_token
from certinia_i18n_explorer.texts import load_texts

FIXTURE = Path(__file__).parent / "fixtures" / "user_locale_describe.json"
INSTANCE = "https://example.sandbox.my.salesforce.com"
ROLE = Role("staff", "ts-staff", "staff@example.com.test")
USER_ID = "005FAKE0000001"
FAKE_TOKEN = "00DFAKE!fake-access-token"
MANAGER_TOKEN = "00DFAKE!fake-manager-token"
FRONTDOOR_SECRET = "otpFAKE0123456789"  # a one-time login token the browser knows (BrowserSession._secrets)
FRONTDOOR_URL = f"https://example.sandbox.my.salesforce.com/secur/frontdoor.jsp?otp={FRONTDOOR_SECRET}&startURL=%2F"
SINGLEACCESS = "/services/oauth2/singleaccess"
REGISTRY = []  # every fake org created in a test: conftest.py checks that none saw an unexpected request


def refused_requests():
    """Every request the fake orgs of the current test refused (the autouse check in conftest.py)."""
    return [m for org in REGISTRY for m in org.unexpected]


def describe_result():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]


def _json(status, payload):
    return Response(status, b"" if payload is None else json.dumps(payload).encode())


def _error(status, code, message):
    return _json(status, [{"errorCode": code, "message": message}])


def _record(type_, fields):
    return {"attributes": {"type": type_, "url": f"{DATA}/sobjects/{type_}/x"}, **fields}


CONTACT_ID = "003FAKE0000001"
MANAGER = Role("manager", "ts-manager", "manager@example.com.test")
MANAGER_ID = "005FAKE0000002"
OTHER_ID = "005FAKE0000003"
WORKITEM = "04iFAKE00000001"
HEADER = "pse__Timecard_Header__c"


def timecard(record_id, status="Saved"):
    return {"Id": record_id, "pse__Status__c": status, "pse__Submitted__c": status in ("Submitted", "Approved")}


class FakeOrg:
    """A fake Salesforce with one User record, two logged-in roles (staff, and the manager once PsaOrg
    knows it), their API tokens and the sf CLI that hands them out. Records every request."""

    def __init__(self, language="en_US", locale="en_CA", username="staff@example.com.test",
                 fail_update=None, ignore_update=False, stale_reads=0, expire_after=None, refresh_fails=(), echo_token=False,
                 frontdoor_uri=FRONTDOOR_URL, inactive=False, sandbox=True, production_aliases=()):
        self.pair = Pair(language, locale)
        self.sandbox = sandbox  # userinfo names a sandbox domain (else a production one)
        self.production_aliases = set(production_aliases)  # roles whose userinfo names a production domain anyway
        self.username = username
        self.fail_update = fail_update  # a predicate on "LanguageLocaleKey=fr LocaleSidKey=fr_CA", or None
        self.ignore_update = ignore_update
        self.stale_reads = stale_reads  # reads after an update that still return the old pair
        self.expire_after = dict(expire_after or {})  # alias -> n: the token dies after n requests
        self.refresh_fails = set(refresh_fails)  # aliases whose fetch after an expiry returns the same dead token
        self.echo_token = echo_token  # an error answer echoes the token of the request in its message
        self.frontdoor_uri = frontdoor_uri  # what singleaccess answers (a malicious one, in a test)
        self.inactive = inactive  # userinfo answers active: false
        self.calls = []  # (alias, method, path, soql or body), the requests that were executed
        self.unexpected = []
        self.token_fetches = {}  # alias -> how many times the sf CLI was asked for its token
        self.manager_logged_in = True
        self.current = {ROLE.alias: FAKE_TOKEN, MANAGER.alias: MANAGER_TOKEN}
        self.issued = {FAKE_TOKEN: ROLE.alias, MANAGER_TOKEN: MANAGER.alias}
        self.dead = set()
        REGISTRY.append(self)

    # -- the tokens -------------------------------------------------------------------------
    def expire(self, alias):
        """The alias's current token answers 401 from now on; the next fetch issues a new one."""
        self.dead.add(self.current[alias])

    def sf(self, args):
        """The sf CLI runner: only the token fetch (and `org display`, which hides the token as the CLI does)."""
        known = {ROLE.alias, MANAGER.alias}
        if args[:2] == ["org", "display"] and args[2:3] == ["--target-org"] and args[3:4] and args[3] in known:
            return 0, {"result": {"username": self.username, "accessToken":
                                  "[REDACTED] Use 'sf org auth show-access-token' to view"}}
        if args[:3] == ["org", "auth", "show-access-token"] and args[3:4] == ["--target-org"] \
                and args[4:5] and args[4] in known and args[5:] == ["--json"]:
            alias = args[4]
            if alias == MANAGER.alias and not self.manager_logged_in:
                return 1, {"name": "NamedOrgNotFoundError", "message": "No authorization information found"}
            self.token_fetches[alias] = self.token_fetches.get(alias, 0) + 1
            if self.current[alias] in self.dead and alias not in self.refresh_fails:
                base = FAKE_TOKEN if alias == ROLE.alias else MANAGER_TOKEN
                token = f"{base}-{self.token_fetches[alias]}"
                self.current[alias] = token
                self.issued[token] = alias
            return 0, {"status": 0, "result": {"accessToken": self.current[alias]}, "warnings": []}
        return self._refuse(f"unexpected sf call {args}")

    def _check(self, condition, message):
        """A request-validation failure: refused through _refuse, so it is recorded even if the code under test
        swallows the AssertionError (a bare assert would be as swallowable)."""
        if not condition:
            self._refuse(message)

    def _refuse(self, message):
        self.unexpected.append(message)
        raise AssertionError(message)

    # -- the REST transport ---------------------------------------------------------------------
    def http(self, request):
        if not request.url.startswith(INSTANCE + "/"):
            self._refuse(f"request to {request.url.split('?')[0]}: not the instance")
        path, _, query = request.url[len(INSTANCE):].partition("?")
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        alias = self.issued.get(token)
        if alias is None:
            self._refuse(f"{request.method} {path}: unknown token")
        if token in self.dead:  # singleaccess answers 403 on an expired token, every other call 401
            return (_error(403, "INVALID_SESSION_ID", "Session expired or invalid") if path == SINGLEACCESS
                    else _error(401, "INVALID_SESSION_ID", "Session expired or invalid"))
        if alias in self.expire_after:
            self.expire_after[alias] -= 1
            if self.expire_after[alias] <= 0:
                del self.expire_after[alias]
                self.expire(alias)  # this request is served; the next one gets a 401
        body = json.loads(request.body) if request.body else None
        soql = parse_qs(query).get("q", [None])[0]
        if path == SINGLEACCESS:  # recorded with the page it opens
            body = parse_qs(query).get("redirect_uri", [None])[0]
        response = self._route(alias, request.method, path, soql, body)
        if self.echo_token and response.status >= 400:
            response = _error(response.status, "ECHO", f"bad request, token {token}")
        self.calls.append((alias, request.method, path, soql if soql is not None else body))
        return response

    def _user(self, alias):
        """(Id, Username) of the user a token belongs to."""
        if alias == ROLE.alias:
            return USER_ID, self.username
        return self._refuse(f"no user for {alias}")

    def _staff_only(self, alias, what):
        if alias != ROLE.alias:
            self._refuse(f"{what} with the {alias} token: only staff's may do it")

    def _route(self, alias, method, path, soql, body):
        if (method, path) == ("GET", "/services/oauth2/userinfo"):
            user_id, username = self._user(alias)  # a token answers for its own user
            return _json(200, {"user_id": user_id, "preferred_username": username, "organization_id": "00DFAKE",
                               "active": not self.inactive,
                               "urls": org_urls(self.sandbox and alias not in self.production_aliases)})
        if (method, path) == ("GET", SINGLEACCESS):
            self._staff_only(alias, "singleaccess")
            self._check(body is not None, "singleaccess without redirect_uri")
            return _json(200, {"frontdoor_uri": self.frontdoor_uri})
        if method == "GET" and path == f"{DATA}/query":
            if "FROM User WHERE Id" in soql and "SELECT LanguageLocaleKey" in soql:
                self._staff_only(alias, "User query")
                self._check(f"Id = '{USER_ID}'" in soql, f"User query for another user: {soql}")
                pair = self.pair
                if self.stale_reads and any(c[1] == "PATCH" for c in self.calls):
                    self.stale_reads -= 1
                    pair = Pair("xx", "xx_XX")
                records = [_record("User", {"LanguageLocaleKey": pair.language, "LocaleSidKey": pair.locale})]
                return _json(200, {"totalSize": 1, "done": True, "records": records})
            return self._query(alias, soql)
        if (method, path) == ("GET", f"{DATA}/sobjects/User/describe"):
            self._staff_only(alias, "describe")
            return _json(200, describe_result())
        if (method, path) == ("PATCH", f"{DATA}/sobjects/User/{USER_ID}"):
            self._staff_only(alias, "User update")
            text = " ".join(f"{k}={v}" for k, v in body.items())
            self._check(set(body) == {"LanguageLocaleKey", "LocaleSidKey"}, f"User update with {sorted(body)}")
            if self.fail_update and self.fail_update(text):
                return _error(400, "INVALID_FIELD", "boom\nstack")
            if not self.ignore_update:
                self.pair = Pair(body["LanguageLocaleKey"], body["LocaleSidKey"])
            return _json(204, None)
        return self._other(alias, method, path, body)

    def _query(self, alias, soql):
        return self._refuse(f"unexpected query {soql}")

    def _other(self, alias, method, path, body):
        return self._refuse(f"unexpected request {method} {path}")

    @property
    def updates(self):
        return [c for c in self.calls if c[1] == "PATCH" and c[2].startswith(f"{DATA}/sobjects/User/")]

    @property
    def writes(self):
        return [c for c in self.calls if c[1] in ("PATCH", "DELETE", "POST")]


class PsaOrg(FakeOrg):
    """FakeOrg plus the resource Contact, the week's timecard headers (Id, status, Submitted), the delete,
    the Manager, the approval workitems and the manager's own token (user lookup and the REST Reject)."""

    def __init__(self, timecards=(), contacts=1, fail_delete=None, manager=MANAGER.username, manager_alias_user=None,
                 workitem_status="Pending", workitem_actor=MANAGER_ID, workitems=None, reject_ok=True,
                 manager_logged_in=True, reject_effect="rejected", scan_answer=None, manager_id=MANAGER_ID,
                 reject_status="Rejected", **kw):
        super().__init__(**kw)
        self.timecards = list(timecards)
        # each Submitted timecard its own workitem: WORKITEM for the first, then 04iFAKE00000002, ... (one added
        # later has WORKITEM)
        for n, t in enumerate((t for t in self.timecards if t["pse__Status__c"] == "Submitted"), 1):
            t.setdefault("_workitem", f"{WORKITEM[:-8]}{n:08d}")
        self.contacts = contacts
        self.fail_delete = fail_delete
        self.manager = manager  # the Username of staff's User.Manager
        self.manager_alias_user = manager_alias_user or MANAGER.username
        self.workitem_status, self.workitem_actor, self.workitems = workitem_status, workitem_actor, workitems
        self.reject_ok = reject_ok
        # what a Reject the API answers with success does to the header: "rejected" (Rejected, not Submitted),
        # "none" (still Submitted), "flag" (Rejected with Submitted still true), "gone" (no header any more)
        self.reject_effect = reject_effect
        self.reject_status = reject_status  # the instanceStatus of a Reject the API accepts
        self.manager_id = manager_id  # staff's User.ManagerId (MANAGER_ID: the manager role's own user)
        self.scan_answer = scan_answer  # a Response sent instead of the scan's real answer (a malformed one)
        self.manager_logged_in = manager_logged_in
        self.deleted, self.rejects, self.log = [], [], []

    def _user(self, alias):
        if alias == MANAGER.alias:
            return MANAGER_ID, self.manager_alias_user
        return super()._user(alias)

    def _query(self, alias, soql):
        self._staff_only(alias, "query")
        if "FROM Contact" in soql:
            self._check(f"pse__Salesforce_User__c = '{USER_ID}'" in soql, f"Contact query: {soql}")
            return _json(200, {"totalSize": self.contacts, "done": True,
                               "records": [_record("Contact", {"Id": CONTACT_ID})] * self.contacts})
        if f"FROM {HEADER}" in soql:
            self._check(f"pse__Resource__c = '{CONTACT_ID}'" in soql
                        and "pse__Start_Date__c <= TODAY AND pse__End_Date__c >= TODAY" in soql, f"scan query: {soql}")
            self.log.append("scan")
            if self.scan_answer is not None:
                return self.scan_answer
            rows = [_record(HEADER, {k: v for k, v in t.items() if not k.startswith("_")}) for t in self.timecards]
            return _json(200, {"totalSize": len(rows), "done": True, "records": rows})
        if "FROM User WHERE Id" in soql and "Manager.Username" in soql:
            manager = {"attributes": {"type": "User"}, "Username": self.manager} if self.manager else None
            rows = [_record("User", {"ManagerId": self.manager_id if self.manager else None, "Manager": manager})]
            return _json(200, {"totalSize": 1, "done": True, "records": rows})
        if "FROM ProcessInstanceWorkitem" in soql:
            self.log.append("workitems")
            rows = [{"Id": t.get("_workitem", WORKITEM), "ActorId": self.workitem_actor,
                     "ProcessInstance": {"Status": self.workitem_status, "TargetObjectId": t["Id"]}}
                    for t in self.timecards if t["pse__Status__c"] == "Submitted"]
            rows = [_record("ProcessInstanceWorkitem", r) for r in (rows if self.workitems is None else self.workitems)]
            return _json(200, {"totalSize": len(rows), "done": True, "records": rows})
        return super()._query(alias, soql)

    def _other(self, alias, method, path, body):
        if method == "DELETE" and path.startswith(f"{DATA}/sobjects/{HEADER}/"):
            self._staff_only(alias, "delete")
            record_id = path.rsplit("/", 1)[1]
            if self.fail_delete == record_id:
                return _error(400, "ENTITY_IS_LOCKED", "ENTITY_IS_LOCKED")
            self.log.append(f"delete:{record_id}")
            self.deleted.append(record_id)
            self.timecards = [t for t in self.timecards if t["Id"] != record_id]
            return _json(204, None)
        if (method, path) == ("POST", f"{DATA}/process/approvals/"):
            if alias != MANAGER.alias:
                self._refuse("the approvals POST with the staff token: only the manager's may do it")
            request = body["requests"][0]
            self._check(request.get("actionType") == "Reject" and request.get("comments"), f"approval body {body}")
            self.rejects.append(request["contextId"])
            self.log.append("manager:reject")
            if not self.reject_ok:
                return _error(400, "INVALID_OPERATION", "boom\nstack")
            target = next((t for t in self.timecards if t.get("_workitem", WORKITEM) == request["contextId"]), None)
            if target is None:
                self._refuse(f"Reject of an unknown workitem {request['contextId']}")
            if self.reject_status != "Rejected":
                return _json(200, [{"success": True, "instanceStatus": self.reject_status}])
            if self.reject_effect == "gone":
                self.timecards.remove(target)
            elif self.reject_effect != "none":
                target["pse__Status__c"], target["pse__Submitted__c"] = "Rejected", self.reject_effect == "flag"
            return _json(200, [{"success": True, "instanceStatus": "Rejected"}])
        return super()._other(alias, method, path, body)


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


def connector(org):
    return Connector(INSTANCE, cli_token(org.sf, INSTANCE), transport=org.http, sleep=lambda s: None)


def passes(org, target="fr:fr_CA", adjust=None, roles=(ROLE, MANAGER), connect=None):
    return Passes(ROLE, connect or connector(org), target, roles=roles, adjust=adjust)


class FakePage:
    url = "https://example.lightning.force.com/lightning/page/home"


class FakeBrowser:
    """The parts of BrowserSession a Salesforce run uses; the page's language follows the user's."""

    def __init__(self, org, shows=None, opener=None):
        self.sf = org
        self.opener = opener  # a blocking call that returns a frontdoor URL (the connector's), as the real one's
        self.open_timings = []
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
        if self.opener is not None:
            await asyncio.to_thread(self.opener)  # the fake org sees one singleaccess call per opening
        self.open_timings.append({"frontdoor_s": 0.0, "load_s": 0.0})
        return self.page.url, "Home"

    async def adjust_approved(self, ids):
        """The page's Adjust: cancels the Approved timecards in the mocked org, then reloads through open_org
        as the real one does (browser.py: the reload drops the page's Unsaved copy)."""
        self.adjusted_in = str(self.sf.pair)
        for t in self.sf.timecards:
            if t["Id"] in ids:
                t["pse__Status__c"], t["pse__Submitted__c"] = "Canceled", False
        await self.open_org()
        return list(ids)

    async def state(self):
        language = self.shows or self.sf.pair.language
        return {"url": self.page.url, "path": "/lightning/page/home", "lang": language, "dialog_open": False,
                "dialogs": [], "forms": 0, "testids": []}

    async def take_toasts(self):
        return []

    def take_settle(self):
        return None

    def redact(self, text):  # the browser knows the frontdoor token only; the API tokens are the session's
        return redact(text, (FRONTDOOR_SECRET,))

    async def read_page(self, cap):  # the page shows a login link and an API token: neither may reach an output
        return f"page text in {(await self.state())['lang']}\nlink {FRONTDOOR_URL}\ntoken {self.sf.current[ROLE.alias]}"

    async def screenshot(self, full_page, path):
        path.write_bytes(b"png")
        return b"png", False


def make_session(tmp_path, org, target="fr:fr_CA", shows=None, limits=None):
    info = RunInfo(run_id="run", base_url="https://example.my.salesforce.com/lightning/page/home",
                   plugin_version="0", preset="default", model_configured="m", effort_configured="high",
                   run_dir=tmp_path / "run", display_dir="run", role="staff")
    connect = connector(org)
    browser = FakeBrowser(org, shows, opener=lambda: connect(ROLE).frontdoor("/lightning/page/home"))
    return Session(info=info, texts=load_texts(), limits=limits or Limits(), browser=browser, schema=load_schema(),
                   passes=passes(org, target, connect=connect) if target else None, rest=connect,
                   prefetch_roles=(ROLE, MANAGER) if target else (ROLE,))  # target None: a run without --lang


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


# -- the sf CLI of the setup commands ---------------------------------------------------------------------
STAFF_USER, MANAGER_USER = ROLE.username, MANAGER.username
# shaped so that sf_auth.mask_tokens takes it for a token, and nothing else would (the repository is public)
LOGIN_ACCESS, LOGIN_REFRESH = "00DFAKEFAKEFAKE!fake-login-access-token", "fake-login-refresh-token"


def sf_error(name, message="", code=1):
    return code, {"name": name, "message": message, "status": code}


class FakeSf:
    """The sf CLI runner of `setup` (`sf_auth.Runner`): aliases, the logins on this laptop and the users.

    `login_as` is who the browser logs in as (the wrong user when a session of another one is open; always set). A login
    payload holds tokens and a frontdoor URL, as the real one does, so a test can prove none reaches the output."""

    def __init__(self, users=None, logged_in=(), aliases=None, login_as=None):
        self.users = users if users is not None else {
            STAFF_USER: self.user(STAFF_USER, "005000000000001AAA", manager=MANAGER_USER),
            MANAGER_USER: self.user(MANAGER_USER, "005000000000002AAA")}
        self.logged_in = set(logged_in)  # usernames with a login on this laptop, under any alias
        self.aliases = dict(aliases or {})  # alias -> username
        self.login_as = login_as  # a username
        self.login_error = None  # an (exit code, payload) that `login web` answers
        self.display_error = None  # an (exit code, payload) every `org display` answers
        self.query_error = None  # an (exit code, payload) every `data query` answers
        self.calls, self.factory_calls = [], []
        self.rest_updates = []  # (alias, body) of every User PATCH through link_transport
        self.unexpected = []  # refusals: conftest.py fails the test on any (setup.safely turns an exception into a row)
        REGISTRY.append(self)

    def _refuse(self, message):
        self.unexpected.append(message)
        raise AssertionError(message)

    @staticmethod
    def user(username, user_id, manager=None, language="en_US", locale="en_CA", active=True, editable=True):
        return {"Id": user_id, "Username": username, "IsActive": active, "LanguageLocaleKey": language,
                "LocaleSidKey": locale, "Manager": manager, "editable": editable}

    def factory(self, sf_command, timeout=None, data_dir=None, extra_env=None):
        """Stands for sf_auth.make_runner: records how the runner was asked for."""
        self.factory_calls.append({"sf_command": sf_command, "timeout": timeout, "extra_env": extra_env})
        return self.run

    def _username(self, target):
        if target in self.aliases:
            return self.aliases[target]
        return target if target in self.logged_in else None

    def run(self, args):
        self.calls.append(list(args))
        flag = lambda name: args[args.index(name) + 1] if name in args else None  # noqa: E731
        head = args[:2]
        if head == ["org", "display"]:
            if self.display_error:
                return self.display_error
            username = self._username(flag("--target-org"))
            if username is None:
                return sf_error("NamedOrgNotFoundError", "No authorization information found", 2)
            return 0, {"status": 0, "result": {"username": username, "accessToken": "[REDACTED] hidden"}}
        if head == ["data", "query"]:
            return self._query(flag("--target-org"), flag("--query"))
        if head == ["alias", "set"]:
            alias, _, username = args[2].partition("=")
            self.aliases[alias] = username
            return 0, {"status": 0, "result": [{"alias": alias, "value": username}]}
        if args[:3] == ["org", "login", "web"]:
            if self.login_error:
                return self.login_error
            username = self.login_as
            if username is None:
                self._refuse("set login_as: who the browser logs in as")
            self.aliases[flag("--alias")] = username
            self.logged_in.add(username)
            return 0, {"status": 0, "result": {"accessToken": LOGIN_ACCESS, "refreshToken": LOGIN_REFRESH,
                                               "username": username, "instanceUrl": INSTANCE,
                                               "loginUrl": FRONTDOOR_URL}}
        if head == ["org", "logout"]:
            username = self.aliases.pop(flag("--target-org"), None)
            if username is None:
                return sf_error("NamedOrgNotFoundError", "No authorization information found", 2)
            self.logged_in.discard(username)
            return 0, {"status": 0, "result": [username]}
        if args[:3] == ["org", "auth", "show-access-token"]:
            alias = flag("--target-org")
            if alias not in self.aliases:
                return sf_error("NamedOrgNotFoundError", "No authorization information found", 2)
            return 0, {"status": 0, "result": {"accessToken": f"00DFAKE!token-{alias}"}}
        return self._refuse(f"unexpected sf call {args}")

    def _query(self, alias, soql):
        if self.query_error:
            return self.query_error
        username = self._username(alias)
        if username is None:
            return sf_error("NamedOrgNotFoundError", "No authorization information found", 2)
        if "FROM UserRecordAccess" in soql:
            user = self.users[username]
            return 0, {"status": 0, "result": {"records": [{"RecordId": user["Id"], "HasEditAccess": user["editable"]}]}}
        wanted = soql.split("Username = '")[1].split("'")[0]
        user = self.users.get(wanted)
        if user is None:
            return 0, {"status": 0, "result": {"records": []}}
        record = {k: v for k, v in user.items() if k != "editable"}
        record["ManagerId"] = "005000000000009AAA" if user["Manager"] else None
        record["Manager"] = {"attributes": {"type": "User"}, "Username": user["Manager"]} if user["Manager"] else None
        if "SELECT Id FROM User" in soql:
            record = {"Id": user["Id"]}
        return 0, {"status": 0, "result": {"records": [record]}}


def org_urls(sandbox=True):
    """userinfo's `urls`: the org's own domain, a sandbox's or a production one."""
    return {"custom_domain": INSTANCE if sandbox else "https://example.my.salesforce.com"}


def link_transport(sf, fail=None, sandbox=True, patch_fail=None):
    """A REST transport for the setup commands: userinfo by token, singleaccess answers a frontdoor URL, and
    the language restore of `setup language` (the token user's language read, describe, the PATCH of its own
    User, recorded in `sf.rest_updates`). `fail`: an HTTP status that singleaccess answers instead, or "network"
    (no answer at all). `patch_fail`: "network" (the PATCH gets no answer and is not applied) or "lost" (applied,
    and the answer is lost)."""
    from certinia_i18n_explorer.sf_rest import NetworkError

    def transport(request):
        path, _, query = request.url[len(INSTANCE):].partition("?")
        alias = request.headers.get("Authorization", "").removeprefix("Bearer 00DFAKE!token-")
        username = sf.aliases.get(alias)
        if username is None:
            return sf._refuse(f"{path}: a token of no alias")
        user = sf.users[username]
        if path == "/services/oauth2/userinfo":
            return _json(200, {"user_id": user["Id"], "preferred_username": username, "active": True,
                               "urls": org_urls(sandbox)})
        if path == SINGLEACCESS:
            if fail == "network":
                raise NetworkError("getaddrinfo ENOTFOUND example.my.salesforce.com")
            if fail:
                return _error(fail, "INSUFFICIENT_ACCESS", "no\nstack")
            return _json(200, {"frontdoor_uri": FRONTDOOR_URL})
        soql = parse_qs(query).get("q", [""])[0]
        if (request.method, path) == ("GET", f"{DATA}/query") and \
                soql == f"SELECT LanguageLocaleKey, LocaleSidKey FROM User WHERE Id = '{user['Id']}'":
            records = [_record("User", {k: user[k] for k in ("LanguageLocaleKey", "LocaleSidKey")})]
            return _json(200, {"totalSize": 1, "done": True, "records": records})
        if (request.method, path) == ("GET", f"{DATA}/sobjects/User/describe"):
            return _json(200, describe_result())
        if (request.method, path) == ("PATCH", f"{DATA}/sobjects/User/{user['Id']}"):
            body = json.loads(request.body)
            if set(body) != {"LanguageLocaleKey", "LocaleSidKey"}:
                return sf._refuse(f"User update with {sorted(body)}")
            sf.rest_updates.append((alias, body))
            if patch_fail == "network":
                raise NetworkError("The read operation timed out")
            user.update(body)
            if patch_fail == "lost":
                raise NetworkError("The read operation timed out")
            return _json(204, None)
        return sf._refuse(f"unexpected request {request.method} {path} {soql}")

    return transport
