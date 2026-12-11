"""Auth preflight for the roles of the run config (design §1 "Auth preflight").

Per role, with no LLM and no browser:
  1. the alias exists          (sf org display)
  2. the token is alive        (a real SOQL call on the user; the CLI refreshes the access token)
  3. this is the right user    (username matches the run config, IsActive)
  4. its language is back      (no run left it in the target language; the pair is shown either way)

Usage, from the working folder (the one with config/):
    uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.sf_auth check [--config PATH] [--data-dir DIR]
    ... sf_auth check --fix [--browser chrome|edge|firefox]

`--fix` (design §1 "Locally: --fix") runs `sf org login web` for each role that is not logged in,
has a dead token or the wrong user, then checks it again; a role whose language a run did not put
back gets its usual language and locale back (no terminal needed for that). It needs a person at a terminal: when
stdin is not a terminal (CI, a tool shell) it does not wait and reports as `check` does.

A run does not use this check: it opens Salesforce through `SfRest.frontdoor` (sf_rest.py), which checks the
user with one REST call. It never logs in by itself (the server's stdin is MCP); on a login problem it raises
AuthError, whose message names the `check --fix` command.

The working folder is I18N_EXPLORER_PROJECT_DIR (set by .mcp.json for the server), else the
current directory. Default config: <working folder>/config/run.yaml.

The sf CLI is the plugin's own (sf_cli.py), started from the plugin's data folder (`--data-dir`, else
CLAUDE_PLUGIN_DATA, else the one folder found under ~/.claude/plugins/data). The logins live in that folder
too (`sf-home/`), not in the working folder. A `sf_command` in run.yaml replaces the CLI: it is run as written,
with the inherited environment (its login is its own business). An alias per role is optional: the default is
`<org>-<role>`, <org> the My Domain name of instance_url.

The language note: before a run first changes a role's language it writes
<data folder>/language-pending/<username>.json with the pair it found (the usual one); once the restore is read
back, the note goes. A note that stays means a run did not put the language back: `check` reports `language`,
`--fix` writes the usual pair back, and a new run refuses to start until then (it would take the target language
for the usual one). Without a data folder (CLAUDE_PLUGIN_DATA unknown) there are no notes.

Exit code: 0 all roles OK (after --fix: after the logins), 1 a role failed, 2 bad config.
Access tokens and frontdoor URLs are never printed.

The same logins serve the REST calls of a run (sf_rest.py: the cleanup, the language switch and the login
link): `cli_token` there runs `sf org auth show-access-token`, which returns the role's token and refreshes a stale one. `org display`
does not return it (it is redacted in this CLI).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import sf_cli

SF_TIMEOUT_S = 120
RETRY_ATTEMPTS = 3
RETRY_WAIT_S = 5
LOGIN_STATUSES = ("not-logged-in", "re-login", "wrong-user")
PENDING_DIR = "language-pending"
PAIR_RE = re.compile(r"[A-Za-z_]+:[A-Za-z_]+")
RECORD_ID_RE = re.compile(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?")
FIX = "uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.sf_auth check --fix"
LOGIN_WARNING = ("Before you log in: log out of Salesforce in the browser that opens, or pass --browser with "
                 "another browser. The login takes the user that browser already has a session for, so the "
                 "alias can silently get the wrong user.")


def project_dir() -> Path:
    """The working folder, as in server.project_dir (not imported: the server pulls in mcp)."""
    return Path(os.environ.get("I18N_EXPLORER_PROJECT_DIR") or os.getcwd())


def default_config() -> Path:
    return project_dir() / "config" / "run.yaml"


def fix_cmd() -> str:
    """The login command, with the data folder in use (CLAUDE_PLUGIN_DATA) when it is known."""
    data = os.environ.get("CLAUDE_PLUGIN_DATA")
    return FIX + (f' --data-dir "{data}"' if data else "")


def org_name(instance_url: str) -> str:
    """The My Domain name of an instance URL (`platotech--test` for https://platotech--test.sandbox.my.salesforce.com)."""
    m = re.match(r"^https?://([^./]+)\.(?:[a-z0-9-]+\.)?my\.salesforce\.com(?:[/:?#]|$)", instance_url.strip(), re.I)
    if not m:
        raise ConfigError(f"cannot derive an alias from instance_url {instance_url!r} (not a My Domain URL): "
                          "give each role an 'alias'")
    return m.group(1).lower()


EXPIRED_MARKERS = ("invalid_grant", "expired access/refresh token", "refreshtokenautherror")
NETWORK_MARKERS = ("enotfound", "etimedout", "econnreset", "econnrefused", "eai_again", "socket hang up")
# Token-shaped text (access/session token "00D...!...", refresh token "5Aep...") in a CLI error is masked
# before it goes into a Result: the run's scrubber knows only the tokens it was given.
TOKEN_RE = re.compile(r"00D[A-Za-z0-9]{12,15}![A-Za-z0-9._-]+|5Aep[A-Za-z0-9._-]+")


def mask_tokens(text: str) -> str:
    return TOKEN_RE.sub("[redacted]", text)


# -- the language note (see the module docstring) ---------------------------------------------
def pending_file(username: str) -> Path | None:
    data = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not data:
        return None
    return Path(data) / PENDING_DIR / (re.sub(r"[^a-z0-9@._-]", "_", username.lower()) + ".json")


def read_pending(username: str) -> dict | None:
    """The note of a run that has not put `username`'s language back, or None. An unreadable note is
    {"original": ""}: the usual pair is then unknown."""
    path = pending_file(username)
    if path is None or not path.is_file():
        return None
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        note = None
    note = note if isinstance(note, dict) else {}
    original = str(note.get("original") or "")
    return {"original": original if PAIR_RE.fullmatch(original) else "",
            "target": str(note.get("target") or "?"), "since": str(note.get("since") or "?")}


def write_pending(username: str, original: str, target: str) -> None:
    """Record the usual pair before the first change. An existing note is kept: it holds the usual pair."""
    path = pending_file(username)
    if path is None or path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    note = {"original": original, "target": target,
            "since": time.strftime("%Y-%m-%d %H:%M")}
    path.write_text(json.dumps(note), encoding="utf-8")


def clear_pending(username: str) -> None:
    path = pending_file(username)
    if path is not None:
        path.unlink(missing_ok=True)


def pending_text(role: Role, note: dict, current: str) -> str:
    usual = note["original"] or "unknown (the note cannot be read)"
    return (f"a run on {note['since']} switched {role.name} to {note['target']} and did not put it back: "
            f"now {current}, usual {usual}")


def language_fix(role: Role, note: dict) -> str:
    if note["original"]:
        return fix_cmd() + "  (puts the usual language back)"
    return ("set the language and locale back in Salesforce (your name > Settings > Language & Time Zone), "
            f"then delete {pending_file(role.username)}")

# (exit code, parsed JSON payload of the sf CLI)
Runner = Callable[[list[str]], tuple[int, dict]]


class ConfigError(Exception):
    pass


class AuthError(Exception):
    """A role cannot be used. The message says why and how to fix it; it holds no token and no URL."""

    def __init__(self, result: Result):
        self.result = result
        text = f"role {result.role} ({result.alias}): {result.status}: {result.detail}"
        if result.fix:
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
    status: str  # ok | not-logged-in | re-login | retry | wrong-user | inactive | language | error
    detail: str = ""
    fix: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def load_config(path: Path) -> tuple[str, list[str] | None, list[Role]]:
    """(instance URL, sf_command or None for the plugin's own CLI, roles)."""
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
        if not isinstance(r, dict) or not r.get("username"):
            raise ConfigError(f"{path}: role '{name}' needs 'username'")
        alias = r.get("alias") or f"{org_name(url)}-{name}"
        roles.append(Role(name, str(alias), r["username"]))
    names = [r.username.lower() for r in roles]
    if len(set(names)) != len(names):
        raise ConfigError(f"{path}: roles must have different usernames")
    sf = data.get("sf_command")
    return url, (list(sf) if sf else None), roles


def make_runner(sf_command: list[str] | None, timeout: float | None = SF_TIMEOUT_S,
                data_dir: Path | None = None) -> Runner:
    """A Runner for the sf CLI. `sf_command` None: the plugin's own CLI and its login, from the data folder
    (`data_dir`, else CLAUDE_PLUGIN_DATA, else the folder found); a missing CLI is a ConfigError, raised here.
    `sf_command` given (run.yaml): run as written, with the inherited environment.

    timeout=None is for `login web`: it waits for a person, and Ctrl+C ends it.
    """
    env = None
    if sf_command is None:
        try:
            data = sf_cli.data_dir(data_dir)
            sf_command, env = sf_cli.command(data), sf_cli.environment(data)
        except sf_cli.SfCliError as exc:
            raise ConfigError(str(exc)) from exc

    def run(args: list[str]) -> tuple[int, dict]:
        try:
            proc = subprocess.run(
                [*sf_command, *args], capture_output=True, encoding="utf-8",
                errors="replace", timeout=timeout, env=env,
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


def _failure(role: Role, payload: dict) -> Result:
    name = str(payload.get("name") or payload.get("code") or "")
    message = str(payload.get("message") or "").strip()
    first_line = mask_tokens(message.splitlines()[0] if message else name)
    text = f"{name} {message}".lower()
    if name == "NamedOrgNotFoundError":
        return Result(role.name, role.alias, "not-logged-in", "never logged in",
                      fix_cmd())
    if any(m in text for m in EXPIRED_MARKERS):
        return Result(role.name, role.alias, "re-login",
                      "refresh token is gone (revoked, expired by policy or sandbox refresh)",
                      fix_cmd())
    if any(m in text for m in NETWORK_MARKERS):
        return Result(role.name, role.alias, "retry", f"network: {first_line}", "run the check again")
    return Result(role.name, role.alias, "error", f"{name}: {first_line}")


def check_role(role: Role, instance_url: str, run: Runner) -> Result:
    # 1. The alias exists.
    code, out = run(["org", "display", "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, out)
    actual = (out.get("result") or {}).get("username", "")

    # 2. The token is alive: a real API call.
    soql = ("SELECT Id, Username, IsActive, LanguageLocaleKey, LocaleSidKey FROM User "
            f"WHERE Username = '{soql_quote(actual)}'")
    code, out = run(["data", "query", "--query", soql, "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, out)
    records = (out.get("result") or {}).get("records") or []
    if not records:
        return Result(role.name, role.alias, "error", f"user {actual} not visible through the API")
    user = records[0]

    # 3. The right user, and active.
    if str(user.get("Username", "")).lower() != role.username.lower():
        return Result(role.name, role.alias, "wrong-user",
                      f"alias is {user.get('Username')}, expected {role.username}",
                      fix_cmd() + "  (log out of Salesforce in the browser first, or add --browser edge)")
    if not user.get("IsActive"):
        return Result(role.name, role.alias, "inactive", f"{role.username} is deactivated",
                      "ask the admin to activate the user")

    # 4. No run left the language switched.
    pair = f"{user.get('LanguageLocaleKey')}:{user.get('LocaleSidKey')}"
    note = read_pending(role.username)
    if note is not None:
        if note["original"] == pair:  # put back by hand, or by --fix
            clear_pending(role.username)
        else:
            return Result(role.name, role.alias, "language", pending_text(role, note, pair), language_fix(role, note))
    detail = f"{role.username}, {pair}"
    if not pair.lower().startswith("en"):
        detail += " (not English: if this is not your usual language, set it back in Salesforce)"
    return Result(role.name, role.alias, "ok", detail)


def restore_language(role: Role, instance_url: str, run: Runner, out: Callable[[str], None] = print) -> Result:
    """--fix for `language`: write the usual pair of the note back to the role's own User, then check again
    (which reads it back and removes the note)."""
    note = read_pending(role.username)
    if note is None or not note["original"]:
        return check_role(role, instance_url, run)
    language, locale = note["original"].split(":")
    soql = f"SELECT Id FROM User WHERE Username = '{soql_quote(role.username)}'"
    code, data = run(["data", "query", "--query", soql, "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, data)
    records = (data.get("result") or {}).get("records") or []
    user_id = str(records[0].get("Id") or "") if len(records) == 1 else ""
    if not RECORD_ID_RE.fullmatch(user_id):
        return Result(role.name, role.alias, "error", f"user {role.username} not found through the API")
    code, data = run(["data", "update", "record", "--sobject", "User", "--record-id", user_id,
                      "--values", f"LanguageLocaleKey='{language}' LocaleSidKey='{locale}'",
                      "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, data)
    out(f"{role.name} ({role.alias}): language and locale set back to {note['original']}")
    return check_role(role, instance_url, run)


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
            out(f"login web failed: {_failure(role, payload).detail}")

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
    check.add_argument("--data-dir", type=Path, default=None,
                       help="the plugin's data folder (default: CLAUDE_PLUGIN_DATA, else the one found)")
    check.add_argument("--browser", choices=("chrome", "edge", "firefox"), default=None,
                       help="with --fix: the browser for the login")
    args = parser.parse_args(argv)

    try:
        instance_url, sf_command, roles = load_config(args.config or default_config())
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    data = None
    if run is None:
        try:
            if sf_command is None:
                data = sf_cli.data_dir(args.data_dir)
                os.environ["CLAUDE_PLUGIN_DATA"] = str(data)  # the fix texts and the language notes use it
            run = make_runner(sf_command, data_dir=data)
        except (ConfigError, sf_cli.SfCliError) as exc:
            print(f"config error: {exc}", file=sys.stderr)
            return 2
        if data is None:  # an sf_command override: the language notes are still in the data folder
            try:
                os.environ["CLAUDE_PLUGIN_DATA"] = str(sf_cli.data_dir(args.data_dir))
            except sf_cli.SfCliError:
                pass
    check_fn = check_with_retry if args.fix else check_role
    results = [check_fn(role, instance_url, run) for role in roles]
    if args.fix and any(r.status in LOGIN_STATUSES for r in results):
        if login is None and has_terminal():
            login = interactive_login(make_runner(sf_command, timeout=None, data_dir=data), args.browser)
        if login is None:
            print("stdin is not a terminal: cannot log in interactively. Run --fix in a PowerShell or "
                  "Windows Terminal window.\n")
        else:
            try:
                results = [ensure_login(role, instance_url, run, login, result=r)
                           for role, r in zip(roles, results)]
            except KeyboardInterrupt:
                print("\nstopped")
                return 1
            print()
    if args.fix:
        results = [restore_language(role, instance_url, run) if r.status == "language" else r
                   for role, r in zip(roles, results)]
    print(format_results(results))
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
