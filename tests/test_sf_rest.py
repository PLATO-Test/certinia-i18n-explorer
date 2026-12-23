"""sf_rest: the REST client, its token handling and its failure modes. No network except 127.0.0.1."""

import dataclasses
import json
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import quote

import pytest

from certinia_i18n_explorer import sf_auth, sf_rest
from certinia_i18n_explorer.sf_auth import AuthError, Role
from certinia_i18n_explorer.sf_rest import (DATA, READ_ATTEMPTS, Connector, NetworkError, Request, Response,
                                            RestError, SfRest, cli_token, urllib_transport)
from helpers import serve
from sfcli import LOGIN_ACCESS
from sfdoubles import ROLE

INSTANCE = "https://example.my.salesforce.com"
OTHER = Role("manager", "ts-manager", "manager@example.com.test")
SANDBOX_URLS = {"custom_domain": "https://example.sandbox.my.salesforce.com"}  # userinfo: the org's own domain
EXPIRED = Response(401, b'[{"message":"Session expired or invalid","errorCode":"INVALID_SESSION_ID"}]')


def ok(payload=None, status=200):
    return Response(status, b"" if payload is None else json.dumps(payload).encode())


class Tokens:
    """A token source: tok-1, tok-2, ... per call, counting fetches."""

    def __init__(self):
        self.fetched = []

    def __call__(self, role):
        self.fetched.append(role.alias)
        return f"00DTOKEN!tok-{len(self.fetched)}"


class Script:
    """A transport that answers from a list (a Response is returned, an exception is raised) and records."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def client(*answers, tokens=None, role=ROLE, on_token=None):
    transport = Script(*answers)
    return SfRest(role, INSTANCE, tokens or Tokens(), transport, sleep=lambda s: None, on_token=on_token), transport


def bearer(request):
    return request.headers["Authorization"].removeprefix("Bearer ")


# 1. query ---------------------------------------------------------------------------------------

def test_a_query_is_a_get_with_the_bearer_header_and_the_encoded_soql():
    c, t = client(ok({"records": [{"Id": "1"}], "done": True}))
    soql = "SELECT Id FROM User WHERE Name = 'a b' AND X > 1"
    assert c.query(soql) == [{"Id": "1"}]
    (request,) = t.requests
    assert (request.method, request.url) == ("GET", f"{INSTANCE}{DATA}/query?q={quote(soql, safe='')}")
    assert request.headers["Authorization"] == "Bearer 00DTOKEN!tok-1" and request.headers["Accept"] == "application/json"
    assert "Content-Type" not in request.headers and request.body is None


def test_a_query_follows_next_records_url():
    c, t = client(ok({"records": [{"Id": "1"}], "done": False, "nextRecordsUrl": f"{DATA}/query/01gX-2000"}),
                  ok({"records": [{"Id": "2"}], "done": True}))
    assert c.query("SELECT Id FROM User") == [{"Id": "1"}, {"Id": "2"}]
    assert t.requests[1].url == f"{INSTANCE}{DATA}/query/01gX-2000"


@pytest.mark.parametrize("next_url", ["/services/data/v68.0/sobjects/User/describe", "https://evil.test/x",
                                      "/services/data/v60.0/query/01g"])
def test_a_next_records_url_outside_the_query_api_is_refused(next_url):
    c, t = client(ok({"records": [], "done": False, "nextRecordsUrl": next_url}))
    with pytest.raises(RestError, match="outside the query API"):
        c.query("SELECT Id FROM User")
    assert len(t.requests) == 1


@pytest.mark.parametrize("page", [
    None, b"", {}, [], "x", {"records": []}, {"done": True}, {"records": None, "done": True},
    {"records": "x", "done": True}, {"records": [1], "done": True}, {"records": [], "done": "yes"},
    {"records": [], "done": False}, {"records": [], "done": False, "nextRecordsUrl": None},
    {"records": [], "done": False, "nextRecordsUrl": 5},
])
def test_a_query_page_that_is_not_a_whole_result_is_an_error(page):
    answer = Response(200, b"") if page in (None, b"") else ok(page)
    c, t = client(answer)
    with pytest.raises(RestError, match="GET query"):
        c.query("SELECT Id FROM User")
    assert len(t.requests) == 1


def test_a_later_page_is_validated_too():
    c, _ = client(ok({"records": [{"Id": "1"}], "done": False, "nextRecordsUrl": f"{DATA}/query/01g-2000"}),
                  ok({"records": [{"Id": "2"}]}))
    with pytest.raises(RestError, match="not a query result page"):
        c.query("SELECT Id FROM User")


# 2. writes --------------------------------------------------------------------------------------

def test_patch_sends_json_and_a_204_is_none_and_delete_likewise():
    c, t = client(ok(status=204), ok(status=204))
    assert c.update("User", "005X", {"LanguageLocaleKey": "fr"}) is None
    assert c.delete("pse__Timecard_Header__c", "a0X1") is None
    patch, delete = t.requests
    assert (patch.method, patch.url) == ("PATCH", f"{INSTANCE}{DATA}/sobjects/User/005X")
    assert json.loads(patch.body) == {"LanguageLocaleKey": "fr"} and patch.headers["Content-Type"] == "application/json"
    assert (delete.method, delete.url, delete.body) == ("DELETE", f"{INSTANCE}{DATA}/sobjects/pse__Timecard_Header__c/a0X1", None)


def test_post_returns_the_parsed_answer_and_describe_the_dict():
    c, t = client(ok([{"success": True}]), ok({"fields": []}))
    assert c.post("/process/approvals/", {"requests": []}) == [{"success": True}]
    assert c.describe("User") == {"fields": []}
    assert t.requests[0].url == f"{INSTANCE}{DATA}/process/approvals/"


def test_a_record_id_cannot_leave_its_path_segment():
    c, t = client(ok(status=204))
    c.delete("User", "005X/../../x?y")
    assert t.requests[0].url == f"{INSTANCE}{DATA}/sobjects/User/005X%2F..%2F..%2Fx%3Fy"


def test_whoami_is_cached():
    c, t = client(ok({"user_id": "005XXXXXXXXXXXXXXX", "preferred_username": "a@b.test", "organization_id": "00D",
                          "urls": SANDBOX_URLS}))
    assert c.whoami() == ("005XXXXXXXXXXXXXXX", "a@b.test") and c.whoami() == c.whoami()
    assert len(t.requests) == 1 and t.requests[0].url == f"{INSTANCE}/services/oauth2/userinfo"


# 3. 401 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("call", [
    lambda c: c.query("SELECT Id FROM User"),
    lambda c: c.update("User", "005X", {"A": "b"}),
    lambda c: c.delete("User", "005X"),
    lambda c: c.post("/process/approvals/", {"requests": []}),
])
def test_a_401_fetches_a_new_token_once_and_retries_once_with_it(call):
    tokens = Tokens()
    c, t = client(EXPIRED, ok({"records": [], "done": True}), tokens=tokens)
    call(c)
    assert len(tokens.fetched) == 2
    assert [bearer(r) for r in t.requests] == ["00DTOKEN!tok-1", "00DTOKEN!tok-2"]


def test_the_token_is_fetched_once_for_many_requests():
    tokens = Tokens()
    c, _ = client(*[ok({"records": [], "done": True})] * 5, tokens=tokens)
    for _ in range(5):
        c.query("SELECT Id FROM User")
    assert tokens.fetched == ["ts-staff"]


# 4. a refresh that does not help ----------------------------------------------------------------

def test_a_second_401_is_an_auth_error_naming_the_fix():
    c, t = client(EXPIRED, EXPIRED)
    with pytest.raises(AuthError, match="/i18n-setup") as info:
        c.query("SELECT Id FROM User")
    assert info.value.result.status == "re-login" and len(t.requests) == 2


def test_a_refresh_that_fails_is_the_cli_auth_error():
    calls = []

    def run(args):
        calls.append(args)
        if len(calls) == 1:
            return 0, {"result": {"accessToken": "00D!first"}}
        return 1, {"name": "RefreshTokenAuthError", "message": "invalid_grant: expired access/refresh token"}

    transport = Script(EXPIRED)
    c = SfRest(ROLE, INSTANCE, cli_token(run, INSTANCE), transport, sleep=lambda s: None)
    with pytest.raises(AuthError, match="/i18n-setup") as info:
        c.query("SELECT Id FROM User")
    assert info.value.result.status == "re-login" and len(transport.requests) == 1


# 5. network errors ------------------------------------------------------------------------------

def test_a_get_is_retried_then_fails():
    waits = []
    transport = Script(*[NetworkError("timed out")] * READ_ATTEMPTS)
    c = SfRest(ROLE, INSTANCE, Tokens(), transport, sleep=waits.append)
    with pytest.raises(RestError, match=r"GET query: no answer \(timed out\)") as info:
        c.query("SELECT Id FROM User")
    assert len(transport.requests) == READ_ATTEMPTS and len(waits) == READ_ATTEMPTS - 1
    assert info.value.status is None and "may or may not" not in str(info.value)


def test_a_get_recovers_after_a_network_error():
    c, t = client(NetworkError("reset"), ok({"records": [{"Id": "1"}], "done": True}))
    assert c.query("SELECT Id FROM User") == [{"Id": "1"}] and len(t.requests) == 2


WRITES = pytest.mark.parametrize("call", [
    lambda c: c.update("User", "005X", {"A": "b"}),
    lambda c: c.delete("User", "005X"),
    lambda c: c.post("/process/approvals/", {"requests": []}),
])


@WRITES
def test_a_write_is_never_retried_and_says_it_may_have_been_applied(call):
    c, t = client(NetworkError("timed out"), ok(status=204))
    with pytest.raises(RestError, match="may or may not have been applied"):
        call(c)
    assert len(t.requests) == 1


@WRITES
@pytest.mark.parametrize("status", [500, 503])
def test_a_write_answered_with_a_server_error_is_not_repeated(call, status):
    c, t = client(Response(status, b""), ok(status=204))
    with pytest.raises(RestError, match=f"HTTP {status}"):
        call(c)
    assert len(t.requests) == 1


# 6. error bodies --------------------------------------------------------------------------------

def test_an_error_names_the_status_the_code_and_the_first_line_only():
    body = json.dumps([{"errorCode": "ENTITY_IS_LOCKED", "message": "locked\nat Class.Foo:1\nsecret stack"}]).encode()
    c, _ = client(Response(400, body))
    with pytest.raises(RestError) as info:
        c.delete("pse__Timecard_Header__c", "a0X1")
    assert str(info.value) == "DELETE sobjects/pse__Timecard_Header__c/a0X1: HTTP 400 ENTITY_IS_LOCKED: locked"
    assert (info.value.status, info.value.code) == (400, "ENTITY_IS_LOCKED")


@pytest.mark.parametrize("body, text", [
    (b'{"error": "invalid_grant", "error_description": "expired"}', "HTTP 400 invalid_grant: expired"),
    (b"<html>gateway</html>", "HTTP 400"),
    (b"", "HTTP 400"),
])
def test_other_error_bodies(body, text):
    c, _ = client(Response(400, body))
    with pytest.raises(RestError) as info:
        c.query("SELECT Id FROM User WHERE Name = 'x'")
    assert str(info.value) == f"GET query: {text}"  # no query string


def test_a_success_that_is_not_json_is_an_error():
    c, _ = client(Response(200, b"<html>"))
    with pytest.raises(RestError, match="not JSON"):
        c.describe("User")


# 7. no token anywhere ---------------------------------------------------------------------------

def test_no_token_in_any_message_or_repr():
    tokens = Tokens()
    cases = [
        ([EXPIRED, EXPIRED], lambda c: c.query("SELECT Id FROM User")),
        ([NetworkError("timed out")] * 3, lambda c: c.query("SELECT Id FROM User")),
        ([NetworkError("timed out")], lambda c: c.delete("User", "005X")),
        ([Response(400, b'[{"errorCode":"X","message":"m"}]')], lambda c: c.update("User", "005X", {})),
        ([Response(200, b"nope")], lambda c: c.describe("User")),
    ]
    for answers, call in cases:
        c, t = client(*answers, tokens=tokens)
        with pytest.raises((AuthError, RestError)) as info:
            call(c)
        seen = [str(info.value), repr(info.value), repr(c), *map(repr, t.requests)]
        assert not any("tok-" in s or "Bearer" in s or "Authorization" in s for s in seen), seen
        assert info.value.__cause__ is None and (info.value.__context__ is None or info.value.__suppress_context__)


def test_an_error_that_echoes_a_token_never_shows_it():
    tokens = Tokens()
    answers = [ok({"records": [], "done": True}), ok({"records": [], "done": True}), EXPIRED]
    transport = Script(*answers)
    connect = Connector(INSTANCE, tokens, transport=transport, sleep=lambda s: None)
    staff, manager = connect(ROLE), connect(OTHER)
    staff.query("SELECT Id FROM User")    # tok-1
    manager.query("SELECT Id FROM User")  # tok-2
    everything = "".join(f"[{t}]" for t in ("00DTOKEN!tok-1", "00DTOKEN!tok-2", "00DTOKEN!tok-3"))
    body = json.dumps([{"errorCode": f"E{everything}", "message": f"echo {everything}\nmore"}]).encode()
    # the 401 refreshes staff's token (tok-3), then the retry answers an error that echoes all of them
    transport.answers = [EXPIRED, Response(400, body)]
    with pytest.raises(RestError) as info:
        staff.query("SELECT Id FROM User")
    assert "tok-" not in str(info.value) + info.value.code and "[redacted]" in str(info.value)
    transport.answers = [NetworkError(f"reset {everything}")]
    with pytest.raises(RestError) as info:
        staff.update("User", "005X", {})
    assert "tok-" not in str(info.value)


def test_a_failed_refresh_never_shows_a_token_either():
    calls = []

    def run(args):
        calls.append(args)
        if len(calls) == 1:
            return 0, {"result": {"accessToken": "00D!first"}}
        return 1, {"name": "SfError", "message": "failed for 00D!first"}

    connect = Connector(INSTANCE, cli_token(run, INSTANCE), transport=Script(EXPIRED), sleep=lambda s: None)
    with pytest.raises(AuthError) as info:
        connect(ROLE).query("SELECT Id FROM User")
    assert "00D!first" not in str(info.value) and "[redacted]" in str(info.value)


# 8. cli_token -----------------------------------------------------------------------------------

def test_cli_token_reads_the_token_of_the_alias():
    calls = []

    def run(args):
        calls.append(args)
        return 0, {"status": 0, "result": {"accessToken": "00D!abc"}, "warnings": []}

    assert cli_token(run, INSTANCE)(ROLE) == "00D!abc"
    assert calls == [["org", "auth", "show-access-token", "--target-org", "ts-staff", "--json"]]


def test_a_cli_answer_that_is_not_json_leaves_no_part_of_a_token(monkeypatch):
    """The error shows the first 500 characters of the output: here a token is across that cut."""
    monkeypatch.setattr(sf_auth.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(
        args, 1, stdout="", stderr="x" * 488 + LOGIN_ACCESS))
    with pytest.raises(AuthError) as err:
        cli_token(sf_auth.make_runner(["sf"]), INSTANCE)(ROLE)
    assert "x" * 488 in str(err.value) and LOGIN_ACCESS[:12] not in str(err.value)


def test_cli_token_not_logged_in():
    run = lambda args: (1, {"name": "NamedOrgNotFoundError", "message": "No authorization information found"})  # noqa: E731
    with pytest.raises(AuthError, match="/i18n-setup") as info:
        cli_token(run, INSTANCE)(ROLE)
    assert info.value.result.status == "not-logged-in"


@pytest.mark.parametrize("result", [{}, {"accessToken": ""}, {"accessToken": None},
                                    {"accessToken": "[REDACTED] Use 'sf org auth show-access-token' to view"}])
def test_cli_token_without_a_token(result):
    with pytest.raises(AuthError, match="no access token"):
        cli_token(lambda args: (0, {"result": result}), INSTANCE)(ROLE)


# 9. Connector -----------------------------------------------------------------------------------

def test_the_connector_keeps_one_client_and_one_token_per_role():
    tokens = Tokens()
    answers = [ok({"records": [], "done": True}), EXPIRED] + [ok({"records": [], "done": True})] * 3
    connect = Connector(INSTANCE, tokens, transport=Script(*answers), sleep=lambda s: None)
    staff, manager = connect(ROLE), connect(OTHER)
    assert connect(ROLE) is staff and manager is not staff
    staff.query("SELECT Id FROM User")
    staff.query("SELECT Id FROM User")  # EXPIRED then the refreshed token
    manager.query("SELECT Id FROM User")
    staff.query("SELECT Id FROM User")
    assert tokens.fetched == ["ts-staff", "ts-staff", "ts-manager"]
    assert connect.secrets() == ("00DTOKEN!tok-1", "00DTOKEN!tok-2", "00DTOKEN!tok-3")


def test_prefetch_fetches_one_token_per_alias_concurrently():
    both = threading.Barrier(2, timeout=5)
    fetched = []

    def source(role):
        both.wait()  # returns only when both fetches are running at the same time
        fetched.append(role.alias)
        return f"tok-{role.alias}-long-enough"

    connector = Connector(INSTANCE, source, Script())
    connector.prefetch([ROLE, OTHER, ROLE])
    assert sorted(fetched) == sorted([ROLE.alias, OTHER.alias])
    assert set(connector.secrets()) == {f"tok-{ROLE.alias}-long-enough", f"tok-{OTHER.alias}-long-enough"}
    connector.prefetch([ROLE])  # already fetched: nothing more
    assert len(fetched) == 2


def test_a_prefetch_that_fails_with_an_auth_error_is_swallowed_and_the_first_use_raises_it():
    calls = []

    def source(role):
        calls.append(role.alias)
        raise AuthError(sf_rest._failure(role, {"name": "NamedOrgNotFoundError"}))

    connector = Connector(INSTANCE, source, Script())
    connector.prefetch([ROLE])
    assert calls == [ROLE.alias] and connector.secrets() == ()
    with pytest.raises(AuthError):
        connector(ROLE).query("SELECT Id FROM User")
    assert len(calls) == 2


def test_a_prefetch_that_fails_otherwise_propagates():
    def source(role):
        raise KeyError("a bug")

    with pytest.raises(KeyError):
        Connector(INSTANCE, source, Script()).prefetch([ROLE])


# 10. https only ---------------------------------------------------------------------------------

def test_a_non_https_instance_is_refused():
    with pytest.raises(ValueError, match="https"):
        SfRest(ROLE, "http://example.my.salesforce.com", Tokens())


# 11. the real transport, against a local server -------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    seen = []

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        Handler.seen.append((self.command, self.path, self.rfile.read(length), self.headers.get("Authorization")))
        status, body = {"/ok": (200, b'{"a": 1}'), "/empty": (204, b""),
                        "/bad": (400, b'[{"errorCode": "X", "message": "m"}]')}.get(self.path, (404, b"{}"))
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Secret", "do-not-show")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_PATCH = do_POST = do_DELETE = _answer

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server():
    Handler.seen = []
    with serve(Handler) as site:
        yield site


def test_the_urllib_transport_returns_every_status_as_an_answer(local_server):
    headers = {"Authorization": "Bearer t"}
    assert urllib_transport(Request("GET", local_server + "/ok", headers)) == Response(200, b'{"a": 1}')
    assert urllib_transport(Request("DELETE", local_server + "/empty", headers)) == Response(204, b"")
    bad = urllib_transport(Request("PATCH", local_server + "/bad", headers, b'{"x": 1}'))
    assert (bad.status, json.loads(bad.body)[0]["errorCode"]) == (400, "X")
    assert Handler.seen[2] == ("PATCH", "/bad", b'{"x": 1}', "Bearer t")


def test_the_urllib_transport_reports_a_closed_port_without_the_headers():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_port
    server.server_close()
    with pytest.raises(NetworkError) as info:
        urllib_transport(Request("GET", f"http://127.0.0.1:{port}/ok", {"Authorization": "Bearer SECRET"}, None, 5))
    assert "SECRET" not in str(info.value) and "127.0.0.1" not in str(info.value)


def test_the_request_repr_hides_the_headers():
    request = Request("GET", INSTANCE, {"Authorization": "Bearer SECRET"})
    assert "SECRET" not in repr(request)
    assert sf_rest.API_VERSION in sf_rest.DATA


# 12. redirects and bodies that cannot be read, against a local server ---------------------------

class Target(BaseHTTPRequestHandler):
    """The place a redirect points to: records what it receives."""
    seen = []

    def _answer(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        Target.seen.append((self.command, self.path, self.headers.get("Authorization")))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    do_GET = do_PATCH = do_POST = do_DELETE = _answer

    def log_message(self, *args):
        pass


@pytest.mark.parametrize("status", [301, 302, 307])
def test_a_redirect_is_not_followed_and_the_target_gets_no_request(status):
    Target.seen = []

    class Redirect(BaseHTTPRequestHandler):
        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(status)
            self.send_header("Location", f"{target}/stolen")
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_PATCH = do_POST = do_DELETE = _answer

        def log_message(self, *args):
            pass

    with serve(Target) as target, serve(Redirect) as origin:
        for method in ("GET", "POST"):
            answer = urllib_transport(Request(method, f"{origin}/x", {"Authorization": "Bearer SECRET"},
                                              b"{}" if method == "POST" else None))
            assert answer.status == status
    assert Target.seen == []


def test_a_redirect_is_a_rest_error_through_the_client():
    c, _ = client(Response(302, b""))
    with pytest.raises(RestError, match="HTTP 302"):
        c.query("SELECT Id FROM User")


class Truncated(BaseHTTPRequestHandler):
    """Promises 100 bytes, sends 5 and stalls: reading the body times out."""
    status = 200

    def _answer(self):
        self.send_response(self.status)
        self.send_header("Content-Length", "100")
        self.end_headers()
        self.wfile.write(b"12345")
        self.wfile.flush()
        time.sleep(1.5)

    do_GET = do_PATCH = do_POST = do_DELETE = _answer

    def log_message(self, *args):
        pass


@pytest.fixture(params=[200, 400])
def stalled(request):
    handler = type("H", (Truncated,), {"status": request.param})
    seen = []
    with serve(handler) as site:
        def transport(req):
            seen.append(req.method)
            return urllib_transport(dataclasses.replace(req, url=site + req.url[len(INSTANCE):], timeout=0.3))

        yield transport, seen


def test_a_body_that_cannot_be_read_is_a_network_error():
    with serve(Truncated) as site, pytest.raises(NetworkError):
        urllib_transport(Request("GET", f"{site}/x", {}, None, 0.3))


def test_a_stalled_body_retries_a_get_and_tries_a_write_once(stalled):
    transport, seen = stalled
    c = SfRest(ROLE, INSTANCE, Tokens(), transport, sleep=lambda s: None)
    with pytest.raises(RestError, match="no answer") as info:
        c.query("SELECT Id FROM User")
    assert seen == ["GET"] * READ_ATTEMPTS and "may or may not" not in str(info.value)
    seen.clear()
    with pytest.raises(RestError, match="may or may not have been applied"):
        c.update("User", "005X", {"A": "b"})
    assert seen == ["PATCH"]


# 13. the frontdoor URL and the sandbox check -------------------------------------------------------

OTP = "OTPSECRET1234567890"
FRONTDOOR = f"https://example.my.salesforce.com/secur/frontdoor.jsp?otp={OTP}&startURL=%2Flightning%2Fpage%2Fhome"
USER = {"user_id": "005X", "preferred_username": ROLE.username, "active": True, "urls": SANDBOX_URLS}


def door(url=FRONTDOOR):
    return ok({"frontdoor_uri": url})


def test_frontdoor_checks_the_user_uncached_then_asks_singleaccess_with_the_encoded_path():
    c, t = client(ok(USER), door(), ok(USER), door())
    assert c.frontdoor("/lightning/page/home") == FRONTDOOR
    assert c.frontdoor("/lightning/page/home") == FRONTDOOR
    urls = [r.url.removeprefix(INSTANCE) for r in t.requests]
    assert urls == ["/services/oauth2/userinfo", "/services/oauth2/singleaccess?redirect_uri=%2Flightning%2Fpage%2Fhome"] * 2
    assert {bearer(r) for r in t.requests} == {"00DTOKEN!tok-1"}


@pytest.mark.parametrize("info,status", [({**USER, "preferred_username": "Other@example.com.test"}, "wrong-user"),
                                          ({**USER, "active": False}, "inactive"),
                                          ({k: v for k, v in USER.items() if k != "active"}, "inactive")])
def test_frontdoor_refuses_the_wrong_or_inactive_user_before_singleaccess(info, status):
    c, t = client(ok(info))
    with pytest.raises(AuthError) as exc:
        c.frontdoor("/x")
    assert exc.value.result.status == status
    if status == "wrong-user":
        assert "/i18n-setup" in str(exc.value)
    assert len(t.requests) == 1


def test_the_username_is_compared_ignoring_case():
    c, _ = client(ok({**USER, "preferred_username": ROLE.username.upper()}), door())
    assert c.frontdoor("/x") == FRONTDOOR


def test_a_token_that_expires_between_the_two_calls_is_renewed_once():
    tokens = Tokens()
    forbidden = Response(403, b'[{"message":"Session expired","errorCode":"INVALID_SESSION_ID"}]')
    c, t = client(ok(USER), forbidden, ok(USER), door(), tokens=tokens)
    assert c.frontdoor("/x") == FRONTDOOR
    assert tokens.fetched == [ROLE.alias, ROLE.alias]
    assert [bearer(r) for r in t.requests] == ["00DTOKEN!tok-1"] * 2 + ["00DTOKEN!tok-2"] * 2


def test_a_renewed_token_whose_org_is_not_a_sandbox_gets_no_second_login_link():
    tokens = Tokens()
    forbidden = Response(403, b'[{"message":"Session expired","errorCode":"INVALID_SESSION_ID"}]')
    production = {**USER, "urls": {"custom_domain": "https://example.my.salesforce.com"}}
    c, t = client(ok(USER), forbidden, ok(production), tokens=tokens)
    with pytest.raises(RestError, match="not a sandbox"):
        c.frontdoor("/x")
    assert [r.url.split("?")[0].rsplit("/", 1)[1] for r in t.requests] == ["userinfo", "singleaccess", "userinfo"]


def test_a_persistent_403_is_a_rest_error_without_a_third_attempt():
    tokens = Tokens()
    forbidden = Response(403, b'[{"message":"nope","errorCode":"FORBIDDEN"}]')
    c, t = client(ok(USER), forbidden, ok(USER), forbidden, tokens=tokens)
    with pytest.raises(RestError) as exc:
        c.frontdoor("/x")
    assert exc.value.status == 403 and "singleaccess" in str(exc.value)
    assert len(t.requests) == 4 and len(tokens.fetched) == 2


def test_a_403_on_another_call_is_not_retried_and_does_not_refresh():
    tokens = Tokens()
    c, t = client(Response(403, b'[{"message":"no","errorCode":"INSUFFICIENT_ACCESS"}]'), tokens=tokens)
    with pytest.raises(RestError) as exc:
        c.update("Contact", "003X", {"A": 1})
    assert exc.value.status == 403 and len(t.requests) == 1 and len(tokens.fetched) == 1


@pytest.mark.parametrize("url", [
    f"https://evil.example.com/secur/frontdoor.jsp?otp={OTP}",
    f"http://example.my.salesforce.com/secur/frontdoor.jsp?otp={OTP}",
    f"https://example.my.salesforce.com:8443/secur/frontdoor.jsp?otp={OTP}",
    f"https://user:pw@example.my.salesforce.com/secur/frontdoor.jsp?otp={OTP}",
    f"https://example.my.salesforce.com/secur/frontdoor.jsp?otp={OTP}#frag",
    f"https://example.my.salesforce.com/secur/other.jsp?otp={OTP}",
    "https://example.my.salesforce.com/secur/frontdoor.jsp",
    12345, None, ["https://x"]])
def test_a_frontdoor_answer_that_is_not_of_the_org_is_refused_without_showing_it(url):
    c, _ = client(ok(USER), door(url))
    with pytest.raises(RestError) as exc:
        c.frontdoor("/x")
    assert exc.value.code == "invalid_answer"
    assert OTP not in str(exc.value) and OTP not in repr(exc.value) and "evil" not in str(exc.value)


@pytest.mark.parametrize("path", ["https://evil.test/x", "//evil.test/x", "lightning/page/home", ""])
def test_an_absolute_or_protocol_relative_path_is_refused_before_any_request(path):
    c, t = client()
    with pytest.raises(ValueError):
        c.frontdoor(path)
    assert t.requests == []


def test_frontdoor_not_logged_in_names_the_fix():
    def source(role):
        raise AuthError(sf_rest._failure(role, {"name": "NamedOrgNotFoundError"}))

    c = SfRest(ROLE, INSTANCE, source, Script(), sleep=lambda s: None)
    with pytest.raises(AuthError) as exc:
        c.frontdoor("/x")
    assert "/i18n-setup" in str(exc.value)


def test_a_network_error_on_the_frontdoor_calls_is_retried_like_any_get():
    c, t = client(NetworkError("reset"), ok(USER), NetworkError("reset"), door())
    assert c.frontdoor("/x") == FRONTDOOR
    assert len(t.requests) == 4


@pytest.mark.parametrize("urls", [{"custom_domain": "https://acme.my.salesforce.com"}, {}, None,
                                  {"custom_domain": "https://acme.sandbox.my.salesforce.com.evil.com"}])
def test_an_org_whose_domain_is_not_a_sandbox_is_refused_before_singleaccess(urls):
    c, t = client(ok({**USER, "urls": urls}), door())
    with pytest.raises(RestError, match="not a sandbox: this tool works only with a Salesforce sandbox") as caught:
        c.frontdoor("/lightning/page/home")
    assert caught.value.code == "not_sandbox"
    assert [r.url.removeprefix(INSTANCE) for r in t.requests] == ["/services/oauth2/userinfo"]  # no other request


def test_whoami_refuses_an_org_whose_domain_is_not_a_sandbox():
    c, _ = client(ok({"user_id": "005X", "preferred_username": "a@b.test", "urls": {"custom_domain": "https://acme.my.salesforce.com"}}))
    with pytest.raises(RestError, match="Salesforce says this org is https://acme.my.salesforce.com, not a sandbox"):
        c.whoami()
