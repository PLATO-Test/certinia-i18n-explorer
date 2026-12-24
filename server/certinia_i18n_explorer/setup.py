"""Set up and check the plugin in a working folder: the commands behind `/i18n-setup` (standard library and PyYAML).

    python -m certinia_i18n_explorer.setup [--project-dir DIR] [--data-dir DIR] <command>

    doctor                                    the table of checks (read only)
    config --instance-url U --staff A --manager B [--replace]   write config/run.yaml and the first use case
    install                                   the sf CLI into the plugin's data folder (about 2 minutes)
    install-chromium                          Chromium into the plugin's data folder (a few minutes)
    settings                                  the plugin's permission and MCP_TIMEOUT in .claude/settings.local.json
    login --role ROLE [--browser B]           log one role in (a browser opens; an existing login is reused)
    language --role ROLE                      put a role's usual language back after a run that did not
    clear-auth-cache                          remove the server from Claude Code's "needs login" cache
    logout [--role ROLE]                      remove the logins from this laptop

The skill `skills/i18n-setup/SKILL.md` runs these; every decision is here. From a terminal, without Claude Code:
`uv run --project $plugin python -m certinia_i18n_explorer.setup <command>` ($plugin: the folder Claude Code
downloaded the plugin to).

Output is plain ASCII. No token, no login link and no sf output is printed: an sf error shows only its first line
through `sf_auth.mask_tokens`. Files are written atomically and a file that cannot be read is never touched.
Exit codes: 0 done / all ok, 1 a check or a step failed, 2 bad arguments, folder or config.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import sf_auth, sf_cli, usecases
from .sf_lang import LangError, LanguageSwitcher
from .sf_rest import NOT_SANDBOX_CODE, Connector, NetworkError, RestError, Transport, cli_token, urllib_transport

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
SERVER_KEY = "plugin:certinia-i18n-explorer:explorer"
PERMISSION = "mcp__plugin_certinia-i18n-explorer_explorer"
MCP_TIMEOUT = "300000"
STAMP = ".i18n-explorer-warm"  # hooks/sync_venv.py writes it: the sha256 of uv.lock after a complete install
# Chromium lives in the data folder, not in AppData, which the desktop app (MSIX) redirects: hooks/sync_venv.py
# and .mcp.json name the same folder
BROWSERS_DIR = "ms-playwright"
INSTALL_CHROMIUM_TIMEOUT_S = 540  # under the skill's Bash timeout (600 s)
PROGRESS_RE = re.compile(r"\d+% of ")  # "|####    |  40% of 148.9 MiB"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
URL_LOGIN_RE = re.compile(r"(://)[^/\s@]+@")  # a proxy URL with a user and password
STACK_FRAME_RE = re.compile(r"\s+at \S")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._%+'][A-Za-z0-9._%+'-]*@[A-Za-z0-9.-]+$")
MY_DOMAIN_RE = re.compile(r"^https://([A-Za-z0-9-]+)\.((?:[A-Za-z0-9-]+\.)?)my\.salesforce\.com(?:[/:?#]|$)", re.I)
LIGHTNING_RE = re.compile(r"^https://([A-Za-z0-9-]+)\.((?:sandbox\.)?)lightning\.force\.com(?:[/:?#]|$)", re.I)
URL_EXAMPLE = sf_auth.SANDBOX_EXAMPLE
# The login. The skill's Bash timeout is 600 s, and the whole command ends within LOGIN_TOTAL_S: the checks before the
# browser, `org login web`, and the check after it with what is left (at least 10 s; normally minutes)
LOGIN_MINUTES = 8  # what the person has in the browser; SKILL.md and docs/getting-started.md say it too (a test compares)
LOGIN_SERVER_TIMEOUT_MS = str(LOGIN_MINUTES * 60_000)  # SF_WEB_OAUTH_SERVER_TIMEOUT: the CLI's callback server
LOGIN_TIMEOUT_S = LOGIN_MINUTES * 60 + 50  # and the CLI's start before it (27 s measured cold), the token exchange after
LOGIN_CHECK_S = 45
LOGIN_TOTAL_S = 585
DOCTOR_TIMEOUT_S = 60
UV_MINIMUM = (0, 9, 0)
REVOKE_NOTE = ("This does not revoke the login at Salesforce. To do that: Salesforce > your name > Settings > "
               "Advanced User Details > OAuth Connected Apps > Salesforce CLI > Revoke.")
BROWSERS = ("chrome", "edge", "firefox")


class SetupError(Exception):
    """A step failed or an argument is wrong; the message is printed. `code` is the exit code."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def say(text: str) -> None:
    """Print as ASCII: Windows consoles and pipes are cp1252. At once: `login` prints, then waits for minutes."""
    print(text.encode("ascii", "replace").decode("ascii"), flush=True)


RunnerFactory = Callable[..., sf_auth.Runner]


@dataclass
class Context:
    project: Path
    data: Path | None
    data_error: str = ""
    out: Callable[[str], None] = say
    runner_factory: RunnerFactory = sf_auth.make_runner
    transport: Transport = urllib_transport

    def runner(self, sf_command: list[str] | None, timeout: float = DOCTOR_TIMEOUT_S,
               extra_env: dict[str, str] | None = None) -> sf_auth.Runner:
        """The sf runner; a plugin CLI that is not installed is a ConfigError."""
        return self.runner_factory(sf_command, timeout=timeout, data_dir=self.data, extra_env=extra_env)


# -- files ------------------------------------------------------------------------------------
def write_atomic(path: Path, text: str) -> None:
    """A sibling temp file, then os.replace: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def read_json_object(path: Path) -> dict | None:
    """The JSON object in `path`; None when the file is missing; SetupError when it is not an object."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SetupError(f"cannot read {path}: {exc}") from None
    if not isinstance(data, dict):
        raise SetupError(f"{path} is not a JSON object; nothing was changed")
    return data


def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def config_path(project: Path) -> Path:
    return project / "config" / "run.yaml"


def local_settings(project: Path) -> Path:
    return project / ".claude" / "settings.local.json"


def auth_cache() -> Path:
    return claude_dir() / "mcp-needs-auth-cache.json"


# -- config -------------------------------------------------------------------------------------
def normalize_instance_url(text: str) -> tuple[str, str]:
    """(My Domain URL, a note for the person or ""). A Lightning URL is turned into the My Domain URL."""
    text = text.strip()
    for regex, lightning in ((MY_DOMAIN_RE, False), (LIGHTNING_RE, True)):
        match = regex.match(text)
        if not match:
            continue
        if match[2].lower() != "sandbox.":
            raise SetupError(f"{text.split('?')[0]} is not a sandbox: {sf_auth.NOT_SANDBOX}. Example: {URL_EXAMPLE}", 2)
        url = f"https://{match[1].lower()}.sandbox.my.salesforce.com"
        return url, (f"{text.split('?')[0]} is a Lightning URL; using the My Domain URL {url}" if lightning else "")
    raise SetupError(f"{text!r} is not a Salesforce My Domain URL. Example: {URL_EXAMPLE}", 2)


def check_username(label: str, text: str) -> str:
    text = text.strip()
    if not USERNAME_RE.fullmatch(text):
        raise SetupError(f"{label} {text!r} is not a Salesforce username (it looks like name@company.com.sandbox)", 2)
    return text


def run_yaml_text(url: str, staff: str, manager: str) -> str:
    return (
        "# Written by /i18n-setup; run it again to change these values.\n"
        f"instance_url: {json.dumps(url)}\n"
        "roles:\n"
        "  staff:      # enters and submits the timecard\n"
        f"    username: {json.dumps(staff)}\n"
        "  manager:    # the staff user's Manager in Salesforce: rejects a Submitted timecard in the cleanup\n"
        f"    username: {json.dumps(manager)}\n")


def cmd_config(ctx: Context, url: str, staff: str, manager: str, replace: bool) -> int:
    url, note = normalize_instance_url(url)
    staff, manager = check_username("staff user", staff), check_username("manager user", manager)
    if staff.lower() == manager.lower():
        raise SetupError("the staff and the manager user must be different users", 2)
    if note:
        ctx.out(note)
    path = config_path(ctx.project)
    text = run_yaml_text(url, staff, manager)
    if not path.exists():
        write_atomic(path, text)
        ctx.out("config/run.yaml: written")
    else:
        try:
            current_url, _, current = sf_auth.load_config(path)
            users = {r.name: r.username.lower() for r in current}
            same = (current_url.rstrip("/").lower() == url and users.get("staff") == staff.lower()
                    and users.get("manager") == manager.lower())
            summary = f"instance_url {current_url}, " + ", ".join(f"{r.name} {r.username}" for r in current)
        except sf_auth.ConfigError as exc:
            same, summary = False, f"it cannot be used ({exc})"
        if same:
            ctx.out("config/run.yaml: unchanged")
        elif not replace:
            raise SetupError(f"config/run.yaml already exists with other values: {summary}. Nothing was changed. "
                             "To replace it (a copy goes to run.yaml.bak), run this again with --replace.")
        else:
            shutil.copyfile(path, path.with_name("run.yaml.bak"))
            write_atomic(path, text)
            ctx.out("config/run.yaml: replaced (the old file is in config/run.yaml.bak)")
    folder = ctx.project / usecases.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    if not any(folder.glob(f"*{usecases.SUFFIX}")):
        template = PLUGIN_ROOT / "examples" / "usecase.md"
        try:
            text = template.read_text(encoding="utf-8")
        except OSError as exc:
            raise SetupError(f"cannot read the use case example {template}: {exc}") from None
        write_atomic(folder / f"UC-01{usecases.SUFFIX}", text)
        ctx.out("usecases/UC-01.md: written from the example. Edit it: it describes an example; change the "
                "assignment and task to yours")
    return 0


# -- settings and the auth cache -------------------------------------------------------------------
def cmd_settings(ctx: Context) -> int:
    path = local_settings(ctx.project)
    data = read_json_object(path) or {}
    permissions, env = data.setdefault("permissions", {}), data.setdefault("env", {})
    allow = permissions.setdefault("allow", []) if isinstance(permissions, dict) else None
    if not (isinstance(permissions, dict) and isinstance(allow, list) and isinstance(env, dict)):
        raise SetupError(f"{path}: 'permissions', 'permissions.allow' or 'env' has the wrong type; nothing was changed")
    added = []
    if PERMISSION not in allow:
        allow.append(PERMISSION)
        added.append(f"permission {PERMISSION}")
    if "MCP_TIMEOUT" not in env:
        env["MCP_TIMEOUT"] = MCP_TIMEOUT
        added.append(f"MCP_TIMEOUT={MCP_TIMEOUT}")
    if not added:
        ctx.out(f"{path.name}: already set")
        return 0
    write_atomic(path, json.dumps(data, indent=2) + "\n")
    ctx.out(f"{path.name}: added " + " and ".join(added) + ". Restart Claude Code: settings apply from the next session")
    return 0


def cmd_clear_auth_cache(ctx: Context) -> int:
    path = auth_cache()
    data = read_json_object(path)
    if data is None or SERVER_KEY not in data:
        ctx.out("mcp-needs-auth-cache.json: nothing to remove")
        return 0
    del data[SERVER_KEY]
    write_atomic(path, json.dumps(data))
    ctx.out("mcp-needs-auth-cache.json: removed the plugin's entry. Restart Claude Code")
    return 0


# -- install ----------------------------------------------------------------------------------
def cmd_install(ctx: Context) -> int:
    if ctx.data is None:
        raise SetupError(ctx.data_error)
    try:
        sf_cli.install(ctx.data, out=ctx.out)
    except sf_cli.SfCliError as exc:
        raise SetupError(str(exc)) from None
    except OSError as exc:
        raise SetupError(f"{exc}. Close every Claude Code session (a running one keeps files in use) and run it again") from None
    return 0


def browsers_path(data: Path) -> Path:
    return data / BROWSERS_DIR


def install_chromium_command() -> list[str]:
    """This environment's own Playwright (the pinned version, the build it drives): no uv, so no Python to resolve."""
    return [sys.executable, "-P", "-m", "playwright", "install", "--no-shell", "chromium"]


def kill_tree(proc: subprocess.Popen) -> None:
    """Playwright's Python entry point runs a Node child: ending the Python alone would leave the download running."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        proc.kill()


def diagnostic(text: str, lines: int = 3) -> str:
    """The last `Error` lines (Node's cause, then Playwright's summary; both streams are in `text`), else the last
    lines that say something: no progress bars, stack frames or colour codes, and no password of a proxy URL."""
    keep = [s.strip() for s in ANSI_RE.sub("", text).splitlines()
            if s.strip() and not PROGRESS_RE.search(s) and not STACK_FRAME_RE.match(s)]
    errors = [s for s in keep if s.startswith("Error")]
    return URL_LOGIN_RE.sub(r"\1***@", " / ".join((errors or keep)[-lines:])) or "no output"


def run_install(env: dict[str, str], timeout: float | None = None) -> tuple[int, str]:
    """(exit code, both streams) of the install; the whole process tree is ended at the timeout (default
    INSTALL_CHROMIUM_TIMEOUT_S). Output goes to a file, not a pipe: a pipe held open by a surviving child would keep
    the wait from returning."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with tempfile.TemporaryFile() as log:
        try:
            proc = subprocess.Popen(install_chromium_command(), env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, creationflags=flags)
        except OSError as exc:
            raise SetupError(f"the Chromium install did not run: {exc}") from None
        try:
            code = proc.wait(timeout=INSTALL_CHROMIUM_TIMEOUT_S if timeout is None else max(timeout, 1.0))
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            proc.wait()
            raise SetupError(f"the Chromium install did not finish in {INSTALL_CHROMIUM_TIMEOUT_S // 60} minutes and "
                             "was stopped (a slow or blocked network?). Run it again") from None
        log.seek(0)
        return code, log.read().decode("utf-8", "replace")


def cmd_install_chromium(ctx: Context) -> int:
    if ctx.data is None or not ctx.data.is_dir():
        raise SetupError(ctx.data_error or f"no data folder {ctx.data}: start Claude Code with the plugin once")
    target = browsers_path(ctx.data)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(target)  # main sets it too; _chromium_path reads it
    ctx.out(f"Installing Chromium into {target} (a few minutes)")
    deadline = time.monotonic() + INSTALL_CHROMIUM_TIMEOUT_S  # both attempts together, under the skill's timeout
    for attempt in (1, 2):
        code, text = run_install(dict(os.environ), deadline - time.monotonic())
        if code != 0:
            raise SetupError(f"the Chromium install failed (exit code {code}): {diagnostic(text)}")
        path = _chromium_path()
        if path is not None and path.exists():
            ctx.out("Chromium installed")
            return 0
        # Playwright skips a build whose completion marker is there, even with chrome.exe gone (an antivirus):
        # remove that build, which is the plugin's own, and install once more
        build = path.parents[1] if path is not None and len(path.parents) > 1 else None
        if attempt == 2 or build is None or build.parent != target or not build.is_dir():
            break
        ctx.out(f"{build.name} is incomplete: installing it again")
        shutil.rmtree(build)
    raise SetupError(f"Chromium is still missing after the install (expected {path})")


# -- the roles: login, language, logout ----------------------------------------------------------------
def load_roles(ctx: Context) -> tuple[str, list[str] | None, list[sf_auth.Role]]:
    path = config_path(ctx.project)
    try:
        return sf_auth.load_config(path)
    except sf_auth.ConfigError as exc:
        raise SetupError(f"{exc}. Run /i18n-setup to write config/run.yaml", 2) from None


def pick_role(roles: list[sf_auth.Role], name: str) -> sf_auth.Role:
    for role in roles:
        if role.name == name:
            return role
    raise SetupError(f"no role {name!r} in config/run.yaml (roles: {', '.join(r.name for r in roles)})", 2)


def first_line(payload: dict) -> str:
    message = str(payload.get("message") or "").strip()
    name = str(payload.get("name") or payload.get("code") or "error")
    return sf_auth.mask_tokens(f"{name}: " + (message.splitlines()[0] if message else "no message"))


def row_text(result: sf_auth.Result) -> str:
    text = f"{result.role} ({result.alias}): {result.status}: {result.detail}"
    return text + (f"\n  To fix: {result.fix}" if result.fix else "")


def make_runner_or_fail(ctx: Context, sf_command: list[str] | None, **kwargs) -> sf_auth.Runner:
    try:
        return ctx.runner(sf_command, **kwargs)
    except sf_auth.ConfigError as exc:
        raise SetupError(str(exc)) from None


def limited(ctx: Context, sf_command: list[str] | None, until: float) -> tuple[sf_auth.Runner, sf_auth.Sleep]:
    """A runner and a sleep that end by `until` (time.monotonic): each call gets what is left, DOCTOR_TIMEOUT_S at
    most, and with nothing left it is not made."""
    def run(args: list[str]) -> tuple[int, dict]:
        left = until - time.monotonic()
        if left <= 0:
            return -1, {"name": "Timeout", "message": "no time left for this check (ETIMEDOUT)"}
        return ctx.runner(sf_command, timeout=min(DOCTOR_TIMEOUT_S, left))(args)

    return run, lambda seconds: time.sleep(max(0.0, min(seconds, until - time.monotonic())))


def cmd_login(ctx: Context, role_name: str, browser: str | None) -> int:
    started = time.monotonic()
    url, sf_command, roles = load_roles(ctx)
    role = pick_role(roles, role_name)
    login_run = make_runner_or_fail(ctx, sf_command, timeout=LOGIN_TIMEOUT_S,
                                    extra_env={"SF_WEB_OAUTH_SERVER_TIMEOUT": LOGIN_SERVER_TIMEOUT_MS})
    run, sleep = limited(ctx, sf_command, started + LOGIN_CHECK_S)
    result = sf_auth.check_with_retry(role, url, run, sleep)
    if result.ok:
        ctx.out(f"{role.name} ({role.alias}): already logged in: {result.detail}")
        return 0
    if result.status == "not-logged-in":
        reused = reuse_login(role, url, run, sleep)
        if reused is not None and reused.ok:
            ctx.out(f"{role.name} ({role.alias}): ok: reused the login of {role.username} on this laptop: "
                    f"{reused.detail}")
            return 0
        result = reused or result
    helps = result.status in sf_auth.LOGIN_STATUSES
    if (helps or result.status == "retry") and time.monotonic() - started >= LOGIN_CHECK_S:
        # no browser now: the person would get less than the time they are told
        raise SetupError(f"the checks before the login took over {LOGIN_CHECK_S} s (a slow computer or network?); no "
                         "browser was opened. Run it again")
    if not helps:
        ctx.out(row_text(result))
        return 1
    ctx.out(f"Log in as {role.username} in the browser that opens (password and verification code), within "
            f"{LOGIN_MINUTES} minutes. If Salesforce opens without asking for a password, it may be logged in as someone "
            "else; the check after the login says so: then log out there and run this again.")
    args = ["org", "login", "web", "--instance-url", url, "--alias", role.alias]
    if browser:
        args += ["--browser", browser]
    code, payload = login_run([*args, "--json"])  # the success payload holds the tokens: it is dropped
    if code != 0:
        text = f"{payload.get('name', '')} {payload.get('message', '')}".lower()
        if "portinuse" in text or "eaddrinuse" in text:
            raise SetupError("another Salesforce login is open (another Claude Code session?), or another program uses "
                             f"port 1717; finish that login or wait {LOGIN_MINUTES} minutes, then run this again")
        if payload.get("name") == "AuthTimeoutError":  # the CLI's: the time was up
            raise SetupError(f"no login within {LOGIN_MINUTES} minutes; run it again")
        if payload.get("name") == "Timeout":  # make_runner's: the CLI started or ended too slowly
            raise SetupError(f"the sf CLI did not end the login in {LOGIN_TIMEOUT_S} s and was stopped; run it again")
        raise SetupError(f"login failed: {first_line(payload)}")
    result = sf_auth.check_with_retry(role, url, *limited(ctx, sf_command, started + LOGIN_TOTAL_S))
    if result.ok:
        ctx.out(f"{role.name} ({role.alias}): ok: {result.detail}")
        return 0
    if result.status == "wrong-user":
        ctx.out(f"{role.name}: wrong-user: the browser logged in {result.detail.split(',')[0].removeprefix('alias is ')}: log out "
                "of Salesforce in that browser (or use --browser edge/chrome/firefox) and run this again")
        return 1
    if result.status == "retry":
        ctx.out(f"{role.name} ({role.alias}): the login is saved, but its check got no answer ({result.detail}): run "
                "setup doctor, it says whether the login is right")
        return 1
    ctx.out(row_text(result))
    return 1


def reuse_login(role: sf_auth.Role, url: str, run: sf_auth.Runner, sleep: sf_auth.Sleep) -> sf_auth.Result | None:
    """The role's username is logged in on this laptop under another alias: give it this alias, no browser.
    Returns the check after the alias was set, or None when there was nothing to reuse."""
    code, out = run(["org", "display", "--target-org", role.username, "--json"])
    actual = str((out.get("result") or {}).get("username") or "") if code == 0 and isinstance(out, dict) else ""
    if actual.lower() != role.username.lower():
        return None
    code, out = run(["alias", "set", f"{role.alias}={role.username}", "--json"])
    if code != 0:
        return None
    return sf_auth.check_with_retry(role, url, run, sleep)


def cmd_language(ctx: Context, role_name: str) -> int:
    url, sf_command, roles = load_roles(ctx)
    role = pick_role(roles, role_name)
    run = make_runner_or_fail(ctx, sf_command)
    result = sf_auth.check_with_retry(role, url, run)
    if result.status == "language":  # only now is the alias known to be the configured user
        if not restore_language(ctx, role, url, run):
            return 1
        result = sf_auth.check_role(role, url, run)
    if result.ok:
        ctx.out(f"{role.name} ({role.alias}): ok: {result.detail}")
        return 0
    ctx.out(row_text(result))
    return 1


def restore_language(ctx: Context, role: sf_auth.Role, url: str, run: sf_auth.Runner) -> bool:
    """The usual pair of the role's language note back on its own User, through the REST API of the configured
    sandbox, as a run writes it (sf_lang.LanguageSwitcher.restore_pending: the user, the sandbox, read back, then
    the note goes). Not through `sf data update record`: that resolves the alias again, in whatever org its login
    is. False when it could not: the note stays, and the line says why."""
    connector = Connector(url, cli_token(run, url), transport=ctx.transport)
    try:
        pair = LanguageSwitcher(role, connector(role)).restore_pending()
    except LangError as exc:
        ctx.out(f"{role.name} ({role.alias}): {sf_auth.mask_tokens(str(exc))}")
        ctx.out("  the language note stays; once this is fixed, run /i18n-setup again")
        return False
    if pair is not None:
        ctx.out(f"{role.name} ({role.alias}): language and locale set back to {pair}")
    return True


def cmd_logout(ctx: Context, role_name: str | None) -> int:
    url, sf_command, roles = load_roles(ctx)
    chosen = [pick_role(roles, role_name)] if role_name else roles
    for role in chosen:
        if sf_auth.read_pending(role.username) is not None:
            raise SetupError(f"run /i18n-setup first: {role.name}'s language was not put back (a login is needed to "
                             "do it)")
    try:
        run = ctx.runner(sf_command)
    except sf_auth.ConfigError:
        left = sorted(p.name for p in (sf_cli.home(ctx.data) / ".sfdx").glob("*.json")
                      if p.name not in ("alias.json", "key.json")) if ctx.data else []
        if left:
            raise SetupError("the sf CLI is needed to remove the logins: run setup install, then logout again")
        ctx.out("the sf CLI is not installed: there are no logins to remove")
        return 0
    failed = False
    for role in chosen:
        code, payload = run(["org", "logout", "--target-org", role.alias, "--no-prompt", "--json"])
        if code == 0:
            ctx.out(f"{role.name}: removed the login of {role.username} from this laptop")
        elif payload.get("name") == "NamedOrgNotFoundError":
            ctx.out(f"{role.name}: {role.username} was not logged in")
        else:
            failed = True
            ctx.out(f"{role.name}: logout failed: {first_line(payload)}")
    ctx.out(REVOKE_NOTE)
    return 1 if failed else 0


# -- doctor ------------------------------------------------------------------------------------
@dataclass
class Row:
    check: str
    status: str  # ok | warn | fail | skip | retry (a network problem: run doctor again)
    detail: str = ""
    fix: str = ""


@dataclass
class Findings:
    """What the earlier rows learned, for the later ones."""
    config: tuple[str, list[str] | None, list[sf_auth.Role]] | None = None
    cli_ok: bool = False
    rows: list[Row] = field(default_factory=list)


def _uv_version() -> tuple[int, ...] | None:
    path = shutil.which("uv")
    if not path:
        return None
    try:
        text = subprocess.run([path, "--version"], capture_output=True, encoding="utf-8", timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    return tuple(int(g) for g in match.groups()) if match else None


def _chromium_path() -> Path | None:
    from playwright.sync_api import sync_playwright  # not at import: the server answers before it loads Playwright

    with sync_playwright() as playwright:
        return Path(playwright.chromium.executable_path)


def row_plugin(ctx: Context) -> Row:
    try:
        number = version("certinia-i18n-explorer")
    except PackageNotFoundError:
        number = "unknown version"
    if ctx.data is None or not ctx.data.is_dir():
        return Row("plugin", "fail", f"{number}; no data folder ({ctx.data_error or ctx.data})",
                   "start Claude Code with the plugin once (it creates the data folder)")
    return Row("plugin", "ok", f"{number}, data folder {ctx.data}")


def row_folder(ctx: Context) -> Row:
    roots = [Path(v).resolve() for k in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")
             if (v := os.environ.get(k))]
    here = ctx.project.resolve()
    if any(here == r or r in here.parents for r in roots):
        return Row("folder", "warn", f"{ctx.project} is under OneDrive",
                   "move the working folder out of OneDrive (it syncs the run folders)")
    return Row("folder", "ok", str(ctx.project))


def row_uv(ctx: Context) -> Row:
    found = _uv_version()
    fix = "install uv (`winget install --id=astral-sh.uv -e`), then open a new terminal or restart the desktop app"
    if found is None:
        return Row("uv", "fail", "uv is not on PATH", fix)
    text = ".".join(map(str, found))
    if found < UV_MINIMUM:
        return Row("uv", "fail", f"uv {text} is older than {'.'.join(map(str, UV_MINIMUM))}", fix)
    return Row("uv", "ok", f"uv {text}")


def row_environment(ctx: Context) -> Row:
    fix = "restart Claude Code in the working folder and wait for its first start to finish"
    if ctx.data is None:
        return Row("environment", "skip", "no data folder")
    stamp = ctx.data / "venv" / STAMP
    try:
        key = hashlib.sha256((PLUGIN_ROOT / "uv.lock").read_bytes()).hexdigest()
    except OSError as exc:
        return Row("environment", "warn", f"cannot read the plugin's uv.lock ({exc})")
    try:
        found = stamp.read_text(encoding="utf-8") if stamp.is_file() else None
    except OSError:
        found = None
    if found is None:
        return Row("environment", "fail", "the Python environment is not set up", fix)
    if found != key:
        return Row("environment", "fail", "the Python environment is from another plugin version", fix)
    return Row("environment", "ok", "packages and Chromium installed for this plugin version")


def row_chromium(ctx: Context) -> Row:
    path = _chromium_path()
    if path is not None and path.exists():
        return Row("chromium", "ok", str(path))
    return Row("chromium", "fail", "Chromium is not installed", "setup install-chromium")


def row_config(ctx: Context, found: Findings) -> Row:
    path = config_path(ctx.project)
    fix = "setup config (it asks for the Salesforce URL and the two users)"
    if not path.is_file():
        return Row("config", "fail", "config/run.yaml not found", fix)
    try:
        found.config = sf_auth.load_config(path)
    except sf_auth.ConfigError as exc:
        return Row("config", "fail", str(exc), fix)
    url, _, roles = found.config
    missing = [n for n in ("staff", "manager") if n not in [r.name for r in roles]]
    if missing:
        found.config = None
        return Row("config", "fail", f"config/run.yaml has no role {', '.join(missing)}", fix)
    return Row("config", "ok", f"{url}, roles " + ", ".join(r.name for r in roles))


def row_sf_cli(ctx: Context, found: Findings) -> Row:
    fix = "setup install"
    if found.config is not None and found.config[1] is not None:
        found.cli_ok = True
        return Row("sf cli", "ok", "override: " + " ".join(found.config[1]))
    if ctx.data is None:
        return Row("sf cli", "skip", "no data folder")
    root = sf_cli.cli_root(ctx.data)
    base = ctx.data / "sf"
    versions = sorted(p.name for p in base.iterdir() if p.is_dir() and sf_cli._version_key(p.name)) if base.is_dir() else []
    if root is None:
        return Row("sf cli", "fail", "the sf CLI is not installed", fix)
    found.cli_ok = True
    if root.name != sf_cli.VERSION:
        return Row("sf cli", "warn", f"version {root.name} in use; this plugin pins {sf_cli.VERSION}"
                   f" (installed: {', '.join(versions)})", fix)
    others = [v for v in versions if v != sf_cli.VERSION]
    return Row("sf cli", "ok", f"version {sf_cli.VERSION}" + (f" (older folders kept: {', '.join(others)})" if others else ""))


def _fix_for(role: sf_auth.Role, result: sf_auth.Result) -> str:
    if result.status in ("not-logged-in", "re-login", "wrong-user"):
        return (f"setup login --role {role.name}  (as {role.username}"
                + ("; log out of Salesforce in the browser first)" if result.status == "wrong-user" else ")"))
    if result.status == "language":
        note = sf_auth.read_pending(role.username)
        return f"setup language --role {role.name}" if note and note["original"] else result.fix
    if result.status == "retry":
        return "run doctor again"
    return result.fix


def _row_from_result(role: sf_auth.Role, result: sf_auth.Result) -> Row:
    return Row(f"role {role.name}", "retry" if result.status == "retry" else "fail",
               f"{result.status}: {result.detail}", _fix_for(role, result))


def row_role(ctx: Context, role: sf_auth.Role, url: str, run: sf_auth.Runner, roles: list[sf_auth.Role]) -> Row:
    check = f"role {role.name}"
    result = sf_auth.check_role(role, url, run, clear_note=False)
    if not result.ok:
        return _row_from_result(role, result)
    user, parts = result.user or {}, [result.detail]

    def failed(code: int, payload: dict) -> Row | None:
        if code == 0:
            return None
        return _row_from_result(role, sf_auth._failure(role, payload))

    # the language switch writes the role's own User
    soql = ("SELECT RecordId, HasEditAccess FROM UserRecordAccess "
            f"WHERE UserId = '{sf_auth.soql_quote(str(user.get('Id')))}' AND RecordId = '{sf_auth.soql_quote(str(user.get('Id')))}'")
    code, payload = run(["data", "query", "--query", soql, "--target-org", role.alias, "--json"])
    if (row := failed(code, payload)) is not None:
        return row
    records = (payload.get("result") or {}).get("records") or []
    if not records or records[0].get("HasEditAccess") is not True:
        return Row(check, "fail", f"{role.username} cannot edit its own User record",
                   "ask the Salesforce admins: give the user edit access to its own User record "
                   "(a run switches its language)")
    parts.append("own User editable")

    # the one-time login link a run opens Salesforce with (dropped at once)
    down = []

    def transport(request):  # no retries in doctor: after the first network failure every call fails at once
        if down:
            raise NetworkError(down[0])
        try:
            return ctx.transport(request)
        except NetworkError as exc:
            down.append(str(exc))
            raise

    connector = Connector(url, cli_token(run, url), transport=transport, sleep=lambda s: None)
    try:
        connector(role).frontdoor("/lightning/page/home")
    except sf_auth.AuthError as exc:
        return _row_from_result(role, exc.result)
    except RestError as exc:
        if exc.code == "network":
            return Row(check, "retry", "login link: no answer from Salesforce (network)", "run doctor again")
        if exc.code == NOT_SANDBOX_CODE:
            return Row(check, "fail", str(exc), "use a sandbox: run /i18n-setup with the sandbox's URL")
        text = f"login link refused: HTTP {exc.status} {exc.code}".rstrip()
        if exc.status in (400, 403):
            return Row(check, "fail", text, "ask the Salesforce admins: the user cannot get a one-time login link "
                       "(the frontdoor/singleaccess login must be allowed for it)")
        return Row(check, "fail", text)
    parts.append("login link ok")

    parts.append("sandbox")

    if role.name == "staff":
        manager = (user.get("Manager") or {}).get("Username") if isinstance(user.get("Manager"), dict) else None
        others = {r.username.lower(): r.name for r in roles if r is not role}
        if not manager:
            return Row(check, "fail", f"{role.username} has no Manager in Salesforce",
                       "ask the Salesforce admins: make the manager user of config/run.yaml the Manager of the staff user")
        if str(manager).lower() not in others:
            return Row(check, "fail", f"the Manager of {role.username} is {manager}, not a user of config/run.yaml",
                       "ask the Salesforce admins to make the manager user of config/run.yaml the Manager of the staff "
                       "user, or run /i18n-setup with the Manager as manager user")
        parts.append(f"Manager: {others[str(manager).lower()]}")
    return Row(check, "ok", ", ".join(parts))


def row_use_cases(ctx: Context, found: Findings) -> Row:
    paths = usecases.files(ctx.project)
    if not paths:
        return Row("use cases", "fail", "no use case in usecases/",
                   "write usecases/<ID>.md (setup config creates UC-01.md from the example)")
    role_names = [r.name for r in found.config[2]] if found.config else None
    errors, good = [], []
    for path in paths:
        try:
            case = usecases.read(path)
        except usecases.UseCaseError as exc:
            errors.append((path.name, str(exc)))
            continue
        if role_names is not None and case.role not in role_names:
            errors.append((path.name, usecases.role_not_in_config(path, case.role, role_names)))
        else:
            good.append(f"{case.id} ({case.role})")
    if errors:
        detail = "to fix: " + ", ".join(n for n, _ in errors) + (f"; ok: {', '.join(good)}" if good else "")
        fix = "change the files as these messages say:" + "".join(
            "\n    " + usecases.indent(message, " " * 6) for _, message in errors)
        return Row("use cases", "fail", detail, fix)
    return Row("use cases", "ok", ", ".join(good))


def row_settings(ctx: Context) -> Row:
    perm = timeout = False
    for path in (local_settings(ctx.project), ctx.project / ".claude" / "settings.json", claude_dir() / "settings.json"):
        try:
            data = read_json_object(path) or {}
        except SetupError:
            continue
        allow = (data.get("permissions") or {}).get("allow") if isinstance(data.get("permissions"), dict) else None
        if isinstance(allow, list) and any(isinstance(a, str) and (a == PERMISSION or a.startswith(PERMISSION + "__"))
                                           for a in allow):
            perm = True
        if isinstance(data.get("env"), dict) and "MCP_TIMEOUT" in data["env"]:
            timeout = True
    if perm and timeout:
        return Row("settings", "ok", "tool permission and MCP_TIMEOUT are set")
    missing = [n for n, ok in (("the tool permission", perm), ("MCP_TIMEOUT", timeout)) if not ok]
    return Row("settings", "warn", "missing: " + " and ".join(missing), "setup settings")


def row_mcp_cache(ctx: Context) -> Row:
    try:
        data = read_json_object(auth_cache())
    except SetupError as exc:
        return Row("mcp cache", "warn", str(exc))
    if data is not None and SERVER_KEY in data:
        return Row("mcp cache", "fail", "Claude Code has marked the plugin's server as needing a login (it will not "
                   "start it)", "setup clear-auth-cache, then restart Claude Code")
    return Row("mcp cache", "ok", "no entry for the plugin's server")


def safely(check: str, fn: Callable[[], Row]) -> Row:
    """A check that raises becomes its own row, so a broken file never stops the table."""
    try:
        return fn()
    except Exception as exc:
        line = (str(exc).strip().splitlines() or [""])[0]
        return Row(check, "fail", sf_auth.mask_tokens(f"{type(exc).__name__}: {line}"))


def run_doctor(ctx: Context) -> list[Row]:
    found = Findings()
    rows = found.rows
    rows.append(safely("plugin", lambda: row_plugin(ctx)))
    rows.append(safely("folder", lambda: row_folder(ctx)))
    rows.append(safely("uv", lambda: row_uv(ctx)))
    rows.append(safely("environment", lambda: row_environment(ctx)))
    rows.append(safely("chromium", lambda: row_chromium(ctx)))
    rows.append(safely("config", lambda: row_config(ctx, found)))
    rows.append(safely("sf cli", lambda: row_sf_cli(ctx, found)))
    if found.config is not None and found.cli_ok:
        url, sf_command, roles = found.config
        try:
            run = ctx.runner(sf_command)
        except sf_auth.ConfigError as exc:
            rows.extend(Row(f"role {r.name}", "skip", str(exc)) for r in roles)
        else:
            rows.extend(safely(f"role {r.name}", lambda r=r: row_role(ctx, r, url, run, roles)) for r in roles)
    else:
        names = [r.name for r in found.config[2]] if found.config else ["staff", "manager"]
        rows.extend(Row(f"role {n}", "skip", "needs a valid config and the sf CLI") for n in names)
    rows.append(safely("use cases", lambda: row_use_cases(ctx, found)))
    rows.append(safely("settings", lambda: row_settings(ctx)))
    rows.append(safely("mcp cache", lambda: row_mcp_cache(ctx)))
    return rows


def format_table(rows: list[Row]) -> str:
    table = [("CHECK", "STATUS", "DETAIL"), *[(r.check, r.status, r.detail) for r in rows]]
    widths = [max(len(row[i]) for row in table) for i in range(2)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row[:2], widths)) + "  " + row[2] for row in table]
    fixes = [f"  {r.check}: {r.fix}" for r in rows if r.fix]
    return "\n".join(lines + (["", "To fix:", *fixes] if fixes else []))


def cmd_doctor(ctx: Context) -> int:
    rows = run_doctor(ctx)
    ctx.out(format_table(rows))
    return 1 if any(r.status in ("fail", "retry") for r in rows) else 0


# -- entry point ---------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="setup", description="Set up and check certinia-i18n-explorer.")
    parser.add_argument("--project-dir", type=Path, default=None, help="the working folder (default: the current one)")
    parser.add_argument("--data-dir", type=Path, default=None, help="the plugin's data folder (default: CLAUDE_PLUGIN_DATA)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check everything (read only)")
    config = sub.add_parser("config", help="write config/run.yaml and the first use case")
    config.add_argument("--instance-url", required=True)
    config.add_argument("--staff", required=True)
    config.add_argument("--manager", required=True)
    config.add_argument("--replace", action="store_true", help="replace an existing config/run.yaml with other values")
    sub.add_parser("install", help="install the sf CLI")
    sub.add_parser("install-chromium", help="install Chromium into the plugin's data folder")
    sub.add_parser("settings", help="add the plugin's permission and MCP_TIMEOUT to .claude/settings.local.json")
    login = sub.add_parser("login", help="log one role in")
    login.add_argument("--role", required=True)
    login.add_argument("--browser", choices=BROWSERS, default=None)
    language = sub.add_parser("language", help="put a role's usual language back")
    language.add_argument("--role", required=True)
    sub.add_parser("clear-auth-cache", help="remove the plugin's server from Claude Code's needs-login cache")
    logout = sub.add_parser("logout", help="remove the logins from this laptop")
    logout.add_argument("--role", default=None)
    return parser


def main(argv: list[str] | None = None, runner_factory: RunnerFactory = sf_auth.make_runner,
         transport: Transport = urllib_transport, out: Callable[[str], None] = say) -> int:
    args = build_parser().parse_args(argv)
    raw_out = out

    def out(text: str) -> None:  # whatever leaves this module is masked: config text and sf errors can echo secrets
        raw_out(sf_auth.mask_tokens(text))

    project = (args.project_dir or sf_auth.project_dir()).resolve()
    out(f"Working folder: {project}")
    if (project / ".claude-plugin").exists():
        out("error: this is the plugin's own folder. Use your working folder (the one you start Claude Code in)")
        return 2
    try:
        data, data_error = sf_cli.data_dir(args.data_dir), ""
        os.environ["CLAUDE_PLUGIN_DATA"] = str(data)  # the language notes and the sf CLI's runner use it
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_path(data))  # the chromium row, as for the server
    except sf_cli.SfCliError as exc:
        data, data_error = None, str(exc)
    ctx = Context(project, data, data_error, out, runner_factory, transport)
    try:
        match args.command:
            case "doctor":
                return cmd_doctor(ctx)
            case "config":
                return cmd_config(ctx, args.instance_url, args.staff, args.manager, args.replace)
            case "install":
                return cmd_install(ctx)
            case "install-chromium":
                return cmd_install_chromium(ctx)
            case "settings":
                return cmd_settings(ctx)
            case "login":
                return cmd_login(ctx, args.role, args.browser)
            case "language":
                return cmd_language(ctx, args.role)
            case "clear-auth-cache":
                return cmd_clear_auth_cache(ctx)
            case "logout":
                return cmd_logout(ctx, args.role)
    except SetupError as exc:
        out(f"error: {sf_auth.mask_tokens(str(exc))}")
        return exc.code
    return 2


if __name__ == "__main__":
    sys.exit(main())
