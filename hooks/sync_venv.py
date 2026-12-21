"""SessionStart hook: bring the MCP server's environment up to date before the first prompt.

Claude Code starts the MCP server in parallel with this hook and holds the first prompt
until the hook finishes. The server's own `uv run` (launcher.child_command) waits for the hook's sync
and starts once the environment is ready; without the hook, a new or stale environment
could still be installing when /i18n-explore forks the explorer, which then fails with
"zero tools". Standard library only: it runs before the environment exists.

Then the hook waits until this session's server has answered tools/list (the markers are
described in server/certinia_i18n_explorer/startup.py). A forked skill gets only the tools of the
servers connected when its prompt is dequeued, and Claude Code's own wait for the server
ends after 5 s, which a server competing for the CPU at session start can miss. The wait
ends early when no server process of this session has started (a disabled or failed
server), and after WAIT_FOR_READY in any case; the hook never fails because of it. A marker
counts only if written since the hook started (less SAME_START): a killed server leaves its own.

After an install or an update (a new uv.lock), the hook also:
- installs the full Chromium build that the locked Playwright version drives (the run
  uses it headless or headed), so nobody has to match the browser build to the Playwright
  version by hand;
- compiles the environment's bytecode and imports the server and the packages it loads
  later (Playwright, jsonschema) once, so later starts read warm, compiled files.
A stamp file in the environment records the uv.lock this was done for, so other session
starts only run the no-op sync. A failed step leaves no stamp, and the next start retries.

uv's Python and Chromium go into the data folder (tool_folders): hooks.json runs this file through
PowerShell, which sets UV_PYTHON_INSTALL_DIR before uv picks the Python that runs it.

Downloads on a slow network: uv's read timeout is raised unless the user set one; the
hook's own timeout is in hooks.json. Connection timeouts keep their defaults, so a network
that blocks a download fails fast instead of holding every session start.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

STAMP = ".i18n-explorer-warm"
PYTHON_DIR = "python"  # in the data folder: UV_PYTHON_INSTALL_DIR (tool_folders)
BROWSERS_DIR = "ms-playwright"  # in the data folder: PLAYWRIGHT_BROWSERS_PATH (tool_folders)
UV_HTTP_TIMEOUT = "120"  # seconds without data on a read; uv's default is 30

# The server's startup markers, as in server/certinia_i18n_explorer/startup.py.
READY_DIR = "ready"
STARTING = ".starting"
READY = ".ready"
SESSION_ID = re.compile(r"[A-Za-z0-9-]{1,100}")
WAIT_FOR_START = 5.0  # seconds after the sync without a started server: none is coming
WAIT_FOR_READY = 30.0  # seconds after the sync; Claude Code's default server start timeout
# A marker counts only if written since the hook started, less this margin: the server starts
# in parallel with the hook and may mark first. With --continue, the server may carry another
# session ID than the hook; until a marker of this session appears, one of any session counts.
SAME_START = 5.0
GRACE = 0.3  # seconds for Claude Code to read the tools/list answer after the marker
POLL = 0.1
STALE = 24 * 3600  # markers left by a server that did not exit cleanly


def environment(plugin_data: str) -> str:
    """The server's environment; .mcp.json sets UV_PROJECT_ENVIRONMENT to the same path."""
    return str(Path(plugin_data) / "venv")


def tool_folders(plugin_data: str) -> dict[str, str]:
    """uv's Python and Playwright's browsers in the data folder, not in AppData: the desktop app is an MSIX
    package, and Windows redirects what it (and every process it starts) writes there. hooks.json (before uv
    picks a Python) and .mcp.json name the same folders; they override the user's own values, so the hook and
    the server always agree."""
    return {"UV_PYTHON_INSTALL_DIR": str(Path(plugin_data) / PYTHON_DIR),
            "PLAYWRIGHT_BROWSERS_PATH": str(Path(plugin_data) / BROWSERS_DIR)}


def command(plugin_root: str) -> list[str]:
    """`uv sync` with the project options of the server's `uv run` (launcher.child_command)."""
    return ["uv", "sync", "--quiet", "--project", plugin_root, "--locked", "--no-dev"]


def in_environment(plugin_root: str, *args: str) -> list[str]:
    """Run a command in the server's environment, without syncing it again."""
    return ["uv", "run", "--quiet", "--project", plugin_root, "--no-sync", *args]


def install_browser(plugin_root: str) -> list[str]:
    """The full build: the server launches it headless and headed, the same way."""
    return in_environment(plugin_root, "playwright", "install", "--no-shell", "chromium")


def warm_up(plugin_root: str) -> list[str]:
    """Import the server in its environment; -P as the launcher starts it, so the working directory is not searched."""
    return in_environment(plugin_root, "python", "-P", "-c",
                          "import certinia_i18n_explorer.server, playwright.async_api, jsonschema")


def lock_key(plugin_root: str) -> str:
    return hashlib.sha256((Path(plugin_root) / "uv.lock").read_bytes()).hexdigest()


def main() -> int:
    root = os.environ["CLAUDE_PLUGIN_ROOT"]
    venv = environment(os.environ["CLAUDE_PLUGIN_DATA"])
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=venv, **tool_folders(os.environ["CLAUDE_PLUGIN_DATA"]))
    env.setdefault("UV_HTTP_TIMEOUT", UV_HTTP_TIMEOUT)
    stamp, key = Path(venv) / STAMP, lock_key(root)
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == key:
        return subprocess.run(command(root), env=env).returncode
    code = subprocess.run([*command(root), "--compile-bytecode"], env=env).returncode
    # A SessionStart hook's stdout goes into Claude's context: keep the progress out of it.
    # PYTHONDONTWRITEBYTECODE, as in .mcp.json: the server's own package is in the plugin folder.
    for step in (install_browser(root), warm_up(root)):
        if code == 0:
            code = subprocess.run(step, env=dict(env, PYTHONDONTWRITEBYTECODE="1"),
                                  stdout=subprocess.DEVNULL).returncode
    if code == 0:
        stamp.write_text(key, encoding="utf-8")
    return code


def written_since(path: Path, since: float) -> float | None:
    """The marker's mtime if it was written since the hook started (less SAME_START), else None."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    return mtime if mtime >= since - SAME_START else None


def own_markers(ready_dir: Path, session: str, since: float) -> tuple[bool, bool]:
    """Whether this session's server has started and answered tools/list. A killed server leaves its
    markers behind (`claude --resume` then brings the same session ID back): only markers written since
    the hook started count, and a .ready older than the new server's .starting is the old server's."""
    if not SESSION_ID.fullmatch(session):
        return False, False
    start = written_since(ready_dir / f"{session}{STARTING}", since)
    ready = written_since(ready_dir / f"{session}{READY}", since)
    return start is not None, ready is not None and (start is None or ready >= start)


def recent_marker(ready_dir: Path, suffix: str, since: float) -> bool:
    """A marker of any session written since the hook started."""
    try:
        return any(written_since(p, since) is not None for p in ready_dir.glob(f"*{suffix}"))
    except OSError:
        return False


def remove_stale(ready_dir: Path, now: float) -> None:
    for path in ready_dir.glob("*"):
        try:
            if now - path.stat().st_mtime > STALE:
                path.unlink()
        except OSError:
            pass


def wait_for_server(ready_dir: Path, session: str, since: float) -> bool:
    """Wait until the server has answered tools/list; False if it did not in time."""
    remove_stale(ready_dir, time.time())
    start = time.monotonic()
    while True:
        # Once this session's server has started, only its own answer counts: sessions
        # started together would otherwise release each other's hooks.
        own_start, own_ready = own_markers(ready_dir, session, since)
        if own_ready or (not own_start and recent_marker(ready_dir, READY, since)):
            time.sleep(GRACE)
            return True
        waited = time.monotonic() - start
        started = own_start or recent_marker(ready_dir, STARTING, since)
        if waited >= WAIT_FOR_READY or (waited >= WAIT_FOR_START and not started):
            return False
        time.sleep(POLL)


def run() -> int:
    since = time.time()
    code = main()
    if code == 0:
        wait_for_server(Path(os.environ["CLAUDE_PLUGIN_DATA"]) / READY_DIR,
                        os.environ.get("CLAUDE_CODE_SESSION_ID", ""), since)
    return code


if __name__ == "__main__":
    sys.exit(run())
