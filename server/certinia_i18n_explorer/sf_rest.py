"""Direct Salesforce REST calls for the cleanup and the language switch (standard library only).

The sf CLI costs 3.5-12 s per call (pwsh + Node); a REST call from here takes 0.2-0.3 s. The CLI stays for
the login link and for one thing more: `sf org auth show-access-token` gives each role's access token (it
refreshes a stale one first, so it is both the fetch and the refresh). The token lives in memory only, in
the `SfRest` of its role and in `Connector.secrets()`, which the session uses to redact every output. It is
never written, logged or put in a message: nothing in this module logs, and every error message is built
from the HTTP status, the Salesforce `errorCode` and the first line of its message.

    connect = Connector(instance_url, cli_token(runner, instance_url))
    client = connect(role)            # one SfRest per role for the run
    client.query("SELECT Id FROM User LIMIT 1")

A 401 fetches a new token and retries once (a 401 means the request was not executed, so this is safe for a
write too). A network error is retried for a GET only: a timed-out PATCH, DELETE or POST may have been
applied, so it is reported as such and the caller's re-reads decide.
"""

from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from .sf_auth import AuthError, Result, Role, Runner, _failure, login_cmd

API_VERSION = "v68.0"
DATA = f"/services/data/{API_VERSION}"
USERINFO = "/services/oauth2/userinfo"
REQUEST_TIMEOUT_S = 30
READ_ATTEMPTS = 3  # GET only, on a network error or timeout
READ_RETRY_WAIT_S = 2


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: dict[str, str] = field(repr=False)  # holds the Authorization header
    body: bytes | None = None
    timeout: float = REQUEST_TIMEOUT_S


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes = b""

    def __repr__(self) -> str:
        return f"Response(status={self.status}, body=<{len(self.body)} bytes>)"


class NetworkError(Exception):
    """The transport got no answer (connection, DNS, timeout). The message is the reason only."""


class RestError(Exception):
    """An answer that is not a success, or no answer for a write. `status` is None without an answer;
    `code` is Salesforce's errorCode (or "network"). The message holds no token, URL query or header."""

    def __init__(self, status: int | None, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


Transport = Callable[[Request], Response]
TokenSource = Callable[[Role], str]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 3xx is an answer, never followed: urllib would send the Authorization header to the target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_transport(request: Request) -> Response:
    """Send one request. An HTTP error status (a 3xx too: redirects are not followed) is an answer, not an
    exception; a connection problem, a timeout or a body that cannot be read is a NetworkError."""
    sent = urllib.request.Request(request.url, data=request.body, headers=request.headers, method=request.method)
    try:
        try:
            with _OPENER.open(sent, timeout=request.timeout) as answer:
                return Response(answer.status, answer.read())
        except urllib.error.HTTPError as exc:
            try:
                return Response(exc.code, exc.read())
            finally:
                exc.close()
    except urllib.error.URLError as exc:
        raise NetworkError(str(exc.reason) or type(exc.reason).__name__) from None
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        raise NetworkError(str(exc) or type(exc).__name__) from None


def cli_token(run: Runner, instance_url: str) -> TokenSource:
    """role -> its access token, from `sf org auth show-access-token` (the CLI refreshes a stale one)."""
    def fetch(role: Role) -> str:
        code, out = run(["org", "auth", "show-access-token", "--target-org", role.alias, "--json"])
        if code != 0:
            raise AuthError(_failure(role, out, instance_url))
        token = (out.get("result") or {}).get("accessToken") if isinstance(out, dict) else None
        if not isinstance(token, str) or not token.strip() or token.startswith("[REDACTED"):
            raise AuthError(Result(role.name, role.alias, "error", "the sf CLI returned no access token"))
        return token.strip()

    return fetch


def _what(path: str) -> str:
    """The path without the query string and the API prefix: what an error message names."""
    path = path.split("?", 1)[0]
    return (path[len(DATA):] if path.startswith(DATA) else path).strip("/")


def _error_parts(body: bytes) -> tuple[str, str]:
    """(errorCode, first line of the message) from a Salesforce error body; ("", "") when there is none."""
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return "", ""
    entry = data[0] if isinstance(data, list) and data else data
    if not isinstance(entry, dict):
        return "", ""
    code = str(entry.get("errorCode") or entry.get("error") or "")
    message = str(entry.get("message") or entry.get("error_description") or "").strip()
    return code, (message.splitlines()[0] if message else "")


class SfRest:
    """One role's REST client. The token lives only in this object (and in Connector.secrets)."""

    def __init__(self, role: Role, instance_url: str, token_source: TokenSource,
                 transport: Transport = urllib_transport, sleep: Callable[[float], None] = time.sleep,
                 on_token: Callable[[str], None] | None = None,
                 secrets: Callable[[], tuple[str, ...]] | None = None):
        if not instance_url.startswith("https://"):
            raise ValueError("the instance URL must be https")
        self.role = role
        self.instance_url = instance_url.rstrip("/")
        self._token_source, self._transport, self._sleep, self._on_token = token_source, transport, sleep, on_token
        self._secrets = secrets  # every token of the run (the connector's), scrubbed from every message
        self._token: str | None = None
        self._whoami: tuple[str, str] | None = None

    def __repr__(self) -> str:
        return f"SfRest(role={self.role.name!r}, alias={self.role.alias!r})"

    # -- the one place that sends ---------------------------------------------------------
    def _scrub(self, text: str) -> str:
        """`text` without any token this client or the run knows (Salesforce may echo one in an error)."""
        known = {*(self._secrets() if self._secrets else ()), *([self._token] if self._token else [])}
        for token in sorted(known, key=len, reverse=True):
            if token:
                text = text.replace(token, "[redacted]")
        return text

    def _fetch_token(self) -> str:
        try:
            token = self._token_source(self.role)
        except AuthError as exc:
            r = exc.result
            raise AuthError(Result(r.role, r.alias, r.status, self._scrub(r.detail), self._scrub(r.fix))) from None
        self._token = token
        if self._on_token is not None:
            self._on_token(token)
        return token

    def _transmit(self, method: str, url: str, headers: dict[str, str], data: bytes | None, what: str) -> Response:
        attempts = READ_ATTEMPTS if method == "GET" else 1  # a write is never repeated
        for attempt in range(1, attempts + 1):
            try:
                return self._transport(Request(method, url, headers, data, REQUEST_TIMEOUT_S))
            except NetworkError as exc:
                if attempt < attempts:
                    self._sleep(READ_RETRY_WAIT_S)
                    continue
                note = "" if method == "GET" else "; it may or may not have been applied"
                raise RestError(None, "network", self._scrub(f"{method} {what}: no answer ({exc}){note}")) from None
        raise AssertionError("unreachable")

    def _send(self, method: str, path: str, body: Any = None) -> Any:
        what = _what(path)
        url = self.instance_url + path
        data = None if body is None else json.dumps(body).encode()
        refreshed = False
        while True:
            token = self._token or self._fetch_token()
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            response = self._transmit(method, url, headers, data, what)
            if response.status != 401:
                break
            if refreshed:
                raise AuthError(Result(self.role.name, self.role.alias, "re-login",
                                       "the API session expired and the sf CLI could not renew it",
                                       login_cmd(self.instance_url, self.role.alias)))
            refreshed = True
            self._fetch_token()  # the sf CLI refreshes the token; a failure is its AuthError
        if 200 <= response.status < 300:
            if not response.body.strip():
                return None
            try:
                return json.loads(response.body)
            except (ValueError, UnicodeDecodeError):
                raise RestError(response.status, "invalid_json", f"{method} {what}: HTTP {response.status}, "
                                "the answer is not JSON") from None
        code, message = _error_parts(response.body)
        text = f"{method} {what}: HTTP {response.status}" + (f" {code}" if code else "")
        raise RestError(response.status, self._scrub(code), self._scrub(text + (f": {message}" if message else "")))

    # -- the calls ---------------------------------------------------------------------------
    def whoami(self) -> tuple[str, str]:
        """(user id, username) of the token's own user; cached."""
        if self._whoami is None:
            info = self._send("GET", USERINFO)
            user_id, username = (info or {}).get("user_id"), (info or {}).get("preferred_username")
            if not user_id or not username:
                raise RestError(200, "invalid_answer", "GET services/oauth2/userinfo: no user_id or username")
            self._whoami = (str(user_id), str(username))
        return self._whoami

    def query(self, soql: str) -> list[dict]:
        """The records of a SOQL query, following nextRecordsUrl. A page that is not a complete answer is a
        RestError: a partial or empty result must never look like a whole one."""
        path: str | None = f"{DATA}/query?q={quote(soql, safe='')}"
        records: list[dict] = []
        while path:
            page = self._send("GET", path)
            rows = page.get("records") if isinstance(page, dict) else None
            if not (isinstance(rows, list) and all(isinstance(r, dict) for r in rows)
                    and isinstance(page.get("done"), bool)):
                raise RestError(200, "invalid_answer", "GET query: the answer is not a query result page")
            records.extend(rows)
            path = None
            if not page["done"]:
                path = page.get("nextRecordsUrl")
                if path is None:
                    raise RestError(200, "invalid_answer", "GET query: the page is not the last one and has no "
                                    "nextRecordsUrl")
                if not isinstance(path, str) or not path.startswith(f"{DATA}/query/"):
                    raise RestError(200, "invalid_answer", "GET query: nextRecordsUrl is outside the query API")
        return records

    def describe(self, sobject: str) -> dict:
        return self._send("GET", f"{DATA}/sobjects/{_segment(sobject)}/describe") or {}

    def update(self, sobject: str, record_id: str, values: dict) -> None:
        self._send("PATCH", f"{DATA}/sobjects/{_segment(sobject)}/{_segment(record_id)}", values)

    def delete(self, sobject: str, record_id: str) -> None:
        self._send("DELETE", f"{DATA}/sobjects/{_segment(sobject)}/{_segment(record_id)}")

    def post(self, path: str, body: dict) -> Any:
        return self._send("POST", f"{DATA}{path}", body)


def _segment(value: str) -> str:
    return quote(str(value), safe="")


class Connector:
    """role -> SfRest, one client per role alias for the run; collects every token for redaction."""

    def __init__(self, instance_url: str, token_source: TokenSource, transport: Transport = urllib_transport,
                 sleep: Callable[[float], None] = time.sleep):
        self.instance_url, self._token_source, self._transport, self._sleep = instance_url, token_source, transport, sleep
        self._clients: dict[str, SfRest] = {}
        self._tokens: list[str] = []

    def __call__(self, role: Role) -> SfRest:
        if role.alias not in self._clients:
            self._clients[role.alias] = SfRest(role, self.instance_url, self._token_source, self._transport,
                                               self._sleep, self._tokens.append, self.secrets)
        return self._clients[role.alias]

    def secrets(self) -> tuple[str, ...]:
        """Every token fetched in this run (every role, initial and refreshed)."""
        return tuple(dict.fromkeys(self._tokens))
