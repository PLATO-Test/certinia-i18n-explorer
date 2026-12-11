"""The sf CLI logins of the roles of the run config: the library behind `setup.py` and the run's login errors.

Per role, with no LLM and no browser (`check_role`):
  1. the alias exists          (sf org display)
  2. the token is alive        (a real SOQL call on the user; the CLI refreshes the access token)
  3. this is the right user    (username matches the run config, IsActive)
  4. its language is back      (no run left it in the target language; the pair is shown either way)

The commands are in `setup.py` (`doctor` checks, `login` and `language` fix, `logout` removes the logins); the
person types `/i18n-setup`. A run does not use this check: it opens Salesforce through `SfRest.frontdoor`
(sf_rest.py), which checks the user with one REST call. It never logs in by itself (the server's stdin is MCP);
on a login problem it raises AuthError, whose message says to run /i18n-setup.

The working folder is I18N_EXPLORER_PROJECT_DIR (set by .mcp.json for the server), else the
current directory. Default config: <working folder>/config/run.yaml.

The sf CLI is the plugin's own (sf_cli.py), started from the plugin's data folder (`--data-dir`, else
CLAUDE_PLUGIN_DATA, else the one folder found under ~/.claude/plugins/data). The logins live in that folder
too (`sf-home/`), not in the working folder. A `sf_command` in run.yaml replaces the CLI: it is run as written,
with the inherited environment (its login is its own business). An alias per role is optional: the default is
`<org>-<role>`, <org> the My Domain name of instance_url.

The language note: before a run first changes a role's language it writes
<data folder>/language-pending/<username>.json with the pair it found (the usual one); once the restore is read
back, the note goes. A note that stays means a run did not put the language back: `check_role` reports `language`,
`setup language` writes the usual pair back, and a new run refuses to start until then (it would take the target
language for the usual one). Without a data folder (CLAUDE_PLUGIN_DATA unknown) there are no notes.

Access tokens and frontdoor URLs are never printed. The same logins serve the REST calls of a run (sf_rest.py):
`cli_token` there runs `sf org auth show-access-token`, which returns the role's token and refreshes a stale one.
`org display` does not return it (it is redacted in this CLI).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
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
FIX = "run /i18n-setup in Claude Code (it logs in the roles that need it)"
FIX_WRONG_USER = "run /i18n-setup in Claude Code (log out of Salesforce in the browser first)"
FIX_LANGUAGE = "run /i18n-setup in Claude Code (it puts the usual language back)"
SANDBOX_URL_RE = re.compile(r"^https://[A-Za-z0-9-]+\.sandbox\.my\.salesforce\.com/?$", re.I)
SANDBOX_EXAMPLE = "https://<name>.sandbox.my.salesforce.com"
NOT_SANDBOX = "this tool works only with a Salesforce sandbox"


def project_dir() -> Path:
    """The working folder, as in server.project_dir (not imported: the server pulls in mcp)."""
    return Path(os.environ.get("I18N_EXPLORER_PROJECT_DIR") or os.getcwd())


def default_config() -> Path:
    return project_dir() / "config" / "run.yaml"


def fix_cmd() -> str:
    """What to do about a login that does not work."""
    return FIX


def org_name(instance_url: str) -> str:
    """The My Domain name of an instance URL (`platotech--test` for https://platotech--test.sandbox.my.salesforce.com)."""
    m = re.match(r"^https?://([^./]+)\.(?:[a-z0-9-]+\.)?my\.salesforce\.com(?:[/:?#]|$)", instance_url.strip(), re.I)
    if not m:
        raise ConfigError(f"cannot derive an alias from instance_url {instance_url!r} (not a My Domain URL): "
                          "give each role an 'alias'")
    return m.group(1).lower()


EXPIRED_MARKERS = ("invalid_grant", "expired access/refresh token", "refreshtokenautherror")
NETWORK_MARKERS = ("enotfound", "etimedout", "econnreset", "econnrefused", "eai_again", "socket hang up")
# Token-shaped text (access/session token "00D...!...", refresh token "5Aep...") and login links (frontdoor.jsp,
# otp=, sid=) in a CLI error are masked before they go into a Result: the run's scrubber knows only the tokens it
# was given.
TOKEN_RE = re.compile(r"\S*frontdoor\.jsp\S*|https?://\S*(?:otp=|sid=)\S*|(?:otp|sid)=\S+"
                      r"|00D[A-Za-z0-9]{12,15}![A-Za-z0-9._-]+|5Aep[A-Za-z0-9._-]+", re.I)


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
        return FIX_LANGUAGE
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
    user: dict | None = field(default=None, repr=False)  # the role's User record, once the check got that far

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def check_sandbox_url(url: str) -> None:
    """A production (or any non-sandbox) URL is a ConfigError: the tool deletes timecards and switches languages."""
    if not SANDBOX_URL_RE.match(url.strip()):
        raise ConfigError(f"{url.strip()} is not a sandbox URL: {NOT_SANDBOX} ({SANDBOX_EXAMPLE})")


def load_config(path: Path) -> tuple[str, list[str] | None, list[Role]]:
    """(instance URL, sf_command or None for the plugin's own CLI, roles). A URL that is not a sandbox's My Domain
    URL is refused (`check_sandbox_url`)."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:  # no snippet of the file: it may hold a secret
        mark = getattr(exc, "problem_mark", None)
        raise ConfigError(f"cannot read {path}: not valid YAML" + (f" (line {mark.line + 1})" if mark else "")) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    data = {} if data is None else data
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping with 'instance_url' and 'roles'")
    url = data.get("instance_url")
    roles_raw = data.get("roles") or {}
    if not url or not roles_raw:
        raise ConfigError(f"{path}: 'instance_url' and 'roles' are required")
    if not isinstance(url, str) or not isinstance(roles_raw, dict):
        raise ConfigError(f"{path}: 'instance_url' must be text and 'roles' a mapping of role names")
    check_sandbox_url(url)
    roles = []
    for name, r in roles_raw.items():
        if not isinstance(r, dict) or not isinstance(r.get("username"), str) or not r["username"].strip():
            raise ConfigError(f"{path}: role '{name}' needs 'username'")
        alias = r.get("alias") or f"{org_name(url)}-{name}"
        roles.append(Role(str(name), str(alias), r["username"].strip()))
    names = [r.username.lower() for r in roles]
    if len(set(names)) != len(names):
        raise ConfigError(f"{path}: roles must have different usernames")
    sf = data.get("sf_command")
    if sf and not (isinstance(sf, list) and all(isinstance(a, str) for a in sf)):
        raise ConfigError(f"{path}: 'sf_command' must be a list of strings")
    return url, (list(sf) if sf else None), roles


def make_runner(sf_command: list[str] | None, timeout: float | None = SF_TIMEOUT_S,
                data_dir: Path | None = None, extra_env: dict[str, str] | None = None) -> Runner:
    """A Runner for the sf CLI. `sf_command` None: the plugin's own CLI and its login, from the data folder
    (`data_dir`, else CLAUDE_PLUGIN_DATA, else the folder found); a missing CLI is a ConfigError, raised here.
    `sf_command` given (run.yaml): run as written, with the inherited environment.

    `extra_env` is added to the child's environment (`login web` sets its callback server's timeout).
    """
    env = None
    if sf_command is None:
        try:
            data = sf_cli.data_dir(data_dir)
            sf_command, env = sf_cli.command(data), sf_cli.environment(data)
        except sf_cli.SfCliError as exc:
            raise ConfigError(str(exc)) from exc
    if extra_env:
        env = {**(env if env is not None else os.environ), **extra_env}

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


def check_role(role: Role, instance_url: str, run: Runner, clear_note: bool = True) -> Result:
    """The four checks of the module docstring. `clear_note=False` (doctor) leaves a language note in place
    even when the pair is back."""
    # 1. The alias exists.
    code, out = run(["org", "display", "--target-org", role.alias, "--json"])
    if code != 0:
        return _failure(role, out)
    actual = (out.get("result") or {}).get("username", "")

    # 2. The token is alive: a real API call.
    soql = ("SELECT Id, Username, IsActive, LanguageLocaleKey, LocaleSidKey, ManagerId, Manager.Username FROM User "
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
                      FIX_WRONG_USER, user)
    if not user.get("IsActive"):
        return Result(role.name, role.alias, "inactive", f"{role.username} is deactivated",
                      "ask the admin to activate the user", user)

    # 4. No run left the language switched.
    pair = f"{user.get('LanguageLocaleKey')}:{user.get('LocaleSidKey')}"
    note = read_pending(role.username)
    if note is not None:
        if note["original"] == pair:  # put back by hand, or by `setup language`
            if clear_note:
                clear_pending(role.username)
        else:
            return Result(role.name, role.alias, "language", pending_text(role, note, pair),
                          language_fix(role, note), user)
    detail = f"{role.username}, {pair}"
    if not pair.lower().startswith("en"):
        detail += " (not English: if this is not your usual language, set it back in Salesforce)"
    return Result(role.name, role.alias, "ok", detail, user=user)


def restore_language(role: Role, instance_url: str, run: Runner, out: Callable[[str], None] = print) -> Result:
    """`setup language`: write the usual pair of the note back to the role's own User, then check again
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
