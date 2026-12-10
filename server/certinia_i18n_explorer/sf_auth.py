"""Auth preflight for the roles of the run config (design §1 "Auth preflight").

Per role, with no LLM and no browser:
  1. the alias exists          (sf org display)
  2. the token is alive        (a real SOQL call on the user; the CLI refreshes the access token)
  3. this is the right user    (username matches the run config, IsActive)

Usage, from the working folder (the one with config/ and .tools/):
    uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.sf_auth check [--config PATH]
    ... sf_auth check --fix [--browser chrome|edge|firefox]

`--fix` (design §1 "Locally: --fix") runs `sf org login web` for each role that is not logged in,
has a dead token or the wrong user, then checks it again. It needs a person at a terminal: when
stdin is not a terminal (CI, a tool shell) it does not wait and reports as `check` does.

`frontdoor_url()` is the entry point of a run: it checks the role (retrying network errors) and
returns a one-time frontdoor URL. It never logs in by itself; on a login problem it raises
AuthError, whose message names the `check --fix` command.

The working folder is I18N_EXPLORER_PROJECT_DIR (set by .mcp.json for the server), else the
current directory. Defaults: <working folder>/config/run.yaml and <working folder>/.tools/sf.ps1.

Exit code: 0 all roles OK (after --fix: after the logins), 1 a role failed, 2 bad config.
Access tokens and frontdoor URLs are never printed.

The same logins serve the REST calls of the cleanup and the language switch (sf_rest.py): `cli_token` there
runs `sf org auth show-access-token`, which returns the role's token and refreshes a stale one. `org display`
does not return it (it is redacted in this CLI).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

SF_TIMEOUT_S = 120
RETRY_ATTEMPTS = 3
RETRY_WAIT_S = 5
LOGIN_STATUSES = ("not-logged-in", "re-login", "wrong-user")
DEFAULT_PATH = "/lightning/page/home"
FIX_CMD = ("uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.sf_auth check --fix"
           "  (from the working folder, in a PowerShell or Windows Terminal window)")
LOGIN_WARNING = ("Before you log in: log out of Salesforce in the browser that opens, or pass --browser with "
                 "another browser. The login takes the user that browser already has a session for, so the "
                 "alias can silently get the wrong user.")


def project_dir() -> Path:
    """The working folder, as in server.project_dir (not imported: the server pulls in mcp)."""
    return Path(os.environ.get("I18N_EXPLORER_PROJECT_DIR") or os.getcwd())


def default_config() -> Path:
    return project_dir() / "config" / "run.yaml"


def default_sf() -> list[str]:
    return ["pwsh", "-NoProfile", "-File", str(project_dir() / ".tools" / "sf.ps1")]

EXPIRED_MARKERS = ("invalid_grant", "expired access/refresh token", "refreshtokenautherror")
NETWORK_MARKERS = ("enotfound", "etimedout", "econnreset", "econnrefused", "eai_again", "socket hang up")

# (exit code, parsed JSON payload of the sf CLI)
Runner = Callable[[list[str]], tuple[int, dict]]


class ConfigError(Exception):
    pass


class AuthError(Exception):
    """A role cannot be used. The message says why and how to fix it; it holds no token and no URL."""

    def __init__(self, result: Result):
        self.result = result
        text = f"role {result.role} ({result.alias}): {result.status}: {result.detail}"
        if result.status in LOGIN_STATUSES:
            text += f"\nTo fix, run: {FIX_CMD}\nor log in by hand: {result.fix}"
        elif result.fix:
            text += f"\nTo fix: {result.fix}"
        super().__init__(text)


@dataclass
class Role:
    name: str
    alias: str
    username: str


@dataclass
class Result:
    role: str
    alias: str
    status: str  # ok | not-logged-in | re-login | retry | wrong-user | inactive | error
    detail: str = ""
    fix: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def load_config(path: Path) -> tuple[str, list[str], list[Role]]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    url = data.get("instance_url")
    roles_raw = data.get("roles") or {}
    if not url or not roles_raw:
        raise ConfigError(f"{path}: 'instance_url' and 'roles' are required")
    roles = []
    for name, r in roles_raw.items():
        if not isinstance(r, dict) or not r.get("alias") or not r.get("username"):
            raise ConfigError(f"{path}: role '{name}' needs 'alias' and 'username'")
        roles.append(Role(name, r["alias"], r["username"]))
    names = [r.username.lower() for r in roles]
    if len(set(names)) != len(names):
        raise ConfigError(f"{path}: roles must have different usernames")
    sf = data.get("sf_command") or default_sf()
    return url, list(sf), roles


def make_runner(sf_command: list[str], timeout: float | None = SF_TIMEOUT_S) -> Runner:
    """timeout=None is for `login web`: it waits for a person, and Ctrl+C ends it.

    A timeout would kill only pwsh on Windows and leave sf's node holding the OAuth callback port.
    """
    def run(args: list[str]) -> tuple[int, dict]:
        try:
            proc = subprocess.run(
                [*sf_command, *args], capture_output=True, encoding="utf-8",
                errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return -1, {"name": "Timeout", "message": f"sf did not answer in {timeout} s (ETIMEDOUT)"}
        except FileNotFoundError as exc:
            return -1, {"name": "SfNotFound", "message": f"cannot start the sf CLI: {exc}"}
        for stream in (proc.stdout, proc.stderr):
            try:
                payload = json.loads(stream)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(payload, dict):
                return proc.returncode, payload
        text = (proc.stderr or proc.stdout or "").strip()
        return proc.returncode, {"name": "NoJson", "message": text[:500]}

    return run


def soql_quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def login_cmd(instance_url: str, alias: str) -> str:
    return f".tools/sf.ps1 org login web --instance-url {instance_url} --alias {alias}"


def _failure(role: Role, payload: dict, instance_url: str) -> Result:
    name = str(payload.get("name") or payload.get("code") or "")
    message = str(payload.get("message") or "").strip()
    first_line = message.splitlines()[0] if message else name
    text = f"{name} {message}".lower()
    if name == "NamedOrgNotFoundError":
        return Result(role.name, role.alias, "not-logged-in", "never logged in",
                      login_cmd(instance_url, role.alias))
    if any(m in text for m in EXPIRED_MARKERS):
        return Result(role.name, role.alias, "re-login",
                      "refresh token is gone (revoked, expired by policy or sandbox refresh)",
                      login_cmd(instance_url, role.alias))
    if any(m in text for m in NETWORK_MARKERS):
        return Result(role.name, role.alias, "retry", f"network: {first_line}", "run the check again")
    return Result(role.name, role.alias, "error", f"{name}: {first_line}")


def check_role(role: Role, instance_url: str, run: Runner) -> Result:
    # 1. The alias exists.
    code, out = run(["org", "display", "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, out, instance_url)
    actual = (out.get("result") or {}).get("username", "")

    # 2. The token is alive: a real API call.
    soql = f"SELECT Username, IsActive FROM User WHERE Username = '{soql_quote(actual)}'"
    code, out = run(["data", "query", "--query", soql, "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, out, instance_url)
    records = (out.get("result") or {}).get("records") or []
    if not records:
        return Result(role.name, role.alias, "error", f"user {actual} not visible through the API")
    user = records[0]

    # 3. The right user, and active.
    if str(user.get("Username", "")).lower() != role.username.lower():
        return Result(role.name, role.alias, "wrong-user",
                      f"alias is {user.get('Username')}, expected {role.username}",
                      login_cmd(instance_url, role.alias)
                      + "  (log out of Salesforce in the browser first, or add --browser chrome)")
    if not user.get("IsActive"):
        return Result(role.name, role.alias, "inactive", f"{role.username} is deactivated",
                      "ask the admin to activate the user")
    return Result(role.name, role.alias, "ok", role.username)


def has_terminal() -> bool:
    """A person can answer on stdin. On Windows isatty() is also true for NUL, so ask the console."""
    try:
        if sys.stdin is None or not sys.stdin.isatty():
            return False
        if os.name != "nt":
            return True
        import ctypes
        import msvcrt

        mode = ctypes.c_uint32()
        handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
    except (OSError, ValueError, AttributeError):
        return False


# Logs a role in with a person there: (role, failed check result, instance URL).
Login = Callable[[Role, Result, str], None]
Sleep = Callable[[float], None]


def check_with_retry(role: Role, instance_url: str, run: Runner, sleep: Sleep = time.sleep) -> Result:
    """check_role, repeated on `retry` (network or timeout), RETRY_ATTEMPTS times at most."""
    result = check_role(role, instance_url, run)
    for _ in range(RETRY_ATTEMPTS - 1):
        if result.status != "retry":
            break
        sleep(RETRY_WAIT_S)
        result = check_role(role, instance_url, run)
    return result


def ensure_login(role: Role, instance_url: str, run: Runner, login: Login | None = None,
                 sleep: Sleep = time.sleep, result: Result | None = None) -> Result:
    """Check the role (or take `result`, a check already made). On a login problem, with a person
    there (`login`), log in once and check again."""
    result = result or check_with_retry(role, instance_url, run, sleep)
    if result.status in LOGIN_STATUSES and login is not None:
        login(role, result, instance_url)
        result = check_with_retry(role, instance_url, run, sleep)
    return result


def frontdoor_url(role: Role, instance_url: str, run: Runner, path: str = DEFAULT_PATH,
                  login: Login | None = None, sleep: Sleep = time.sleep) -> str:
    """A one-time frontdoor URL that opens `path` as the role. Never print or log it.

    Without `login` (the MCP server, CI) a login problem raises AuthError at once.
    """
    result = ensure_login(role, instance_url, run, login, sleep)
    if not result.ok:
        raise AuthError(result)
    args = ["org", "open", "--url-only", "--target-org", role.alias, "--path", path, "--json"]
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        code, out = run(args)
        if code == 0:
            url = (out.get("result") or {}).get("url")
            if not url:
                raise AuthError(Result(role.name, role.alias, "error", "sf org open returned no URL"))
            return url
        result = _failure(role, out, instance_url)
        if result.status != "retry" or attempt == RETRY_ATTEMPTS:
            raise AuthError(result)
        sleep(RETRY_WAIT_S)
    raise AssertionError("unreachable")


def interactive_login(login_run: Runner, browser: str | None = None,
                      ask: Callable[[str], str] = input, out: Callable[[str], None] = print) -> Login:
    """A Login for a person at the terminal: explains, waits for Enter, runs `sf org login web`."""
    def login(role: Role, result: Result, instance_url: str) -> None:
        out(f"\n{role.name} ({role.alias}): {result.status}: {result.detail}")
        out(f"Log in as {role.username} (password + 2FA) in the browser that opens.")
        out(LOGIN_WARNING)
        try:
            ask("Press Enter to open the browser (Ctrl+C to stop): ")
        except EOFError:
            out("\nno input: login skipped")
            return
        args = ["org", "login", "web", "--instance-url", instance_url, "--alias", role.alias]
        if browser:
            args += ["--browser", browser]
        # The success payload holds the tokens: it is dropped; of an error only the first line is shown.
        code, payload = login_run([*args, "--json"])
        if code != 0:
            out(f"login web failed: {_failure(role, payload, instance_url).detail}")

    return login


def format_results(results: list[Result]) -> str:
    rows = [("ROLE", "ALIAS", "STATUS", "DETAIL")] + [(r.role, r.alias, r.status, r.detail) for r in results]
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row[:3], widths)) + "  " + row[3] for row in rows]
    fixes = [f"  {r.role}: {r.fix}" for r in results if r.fix]
    if fixes:
        lines += ["", "To fix:", *fixes]
    return "\n".join(lines)


def main(argv: list[str] | None = None, run: Runner | None = None, login: Login | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sf-auth", description="Check the sf CLI login of each role.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="check every role of the run config")
    check.add_argument("--config", type=Path, default=None)
    check.add_argument("--fix", action="store_true",
                       help="log in (sf org login web) each role that needs it, then check it again")
    check.add_argument("--browser", choices=("chrome", "edge", "firefox"), default=None,
                       help="with --fix: the browser for the login")
    args = parser.parse_args(argv)

    try:
        instance_url, sf_command, roles = load_config(args.config or default_config())
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    run = run or make_runner(sf_command)
    check_fn = check_with_retry if args.fix else check_role
    results = [check_fn(role, instance_url, run) for role in roles]
    if args.fix and any(r.status in LOGIN_STATUSES for r in results):
        if login is None and has_terminal():
            login = interactive_login(make_runner(sf_command, timeout=None), args.browser)
        if login is None:
            print("stdin is not a terminal: cannot log in interactively. Run --fix in a PowerShell or "
                  "Windows Terminal window, or log in by hand.\n")
        else:
            try:
                results = [ensure_login(role, instance_url, run, login, result=r)
                           for role, r in zip(roles, results)]
            except KeyboardInterrupt:
                print("\nstopped")
                return 1
            print()
    print(format_results(results))
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
