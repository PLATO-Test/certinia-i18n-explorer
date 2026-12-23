"""The sf CLI of the setup commands, as a fake: `FakeSf` is the runner (`sf_auth.Runner`) with its aliases, the
logins on this laptop and the users; `link_transport` is the REST side of the same users (userinfo, the login link,
and the language restore of `setup language`). Every call it does not expect is refused, like the fake org's
(sfdoubles.REGISTRY, checked by conftest.py).
"""

import json
from urllib.parse import parse_qs

from certinia_i18n_explorer.sf_rest import DATA
from sfdoubles import (FRONTDOOR_URL, INSTANCE, MANAGER, REGISTRY, ROLE, SINGLEACCESS, _error, _json, _record,
                       describe_result, org_urls)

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


def link_transport(sf, fail=None, sandbox=True, patch_fail=None):
    """A REST transport for the setup commands: userinfo by token, singleaccess answers a frontdoor URL, and
    the language restore of `setup language` (the token user's language read, describe, the PATCH of its own
    User, recorded in `sf.rest_updates`). `fail`: an HTTP status that singleaccess answers instead, or "network"
    (no answer at all). `patch_fail`: "network" (the PATCH gets no answer and is not applied) or "lost" (applied,
    and the answer is lost)."""
    from certinia_i18n_explorer.sf_rest import NetworkError

    def transport(request):
        if not request.url.startswith(INSTANCE + "/"):
            return sf._refuse("request outside the configured instance")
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
