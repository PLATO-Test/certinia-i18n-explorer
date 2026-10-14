"""SessionStart hook: bring the MCP server's environment up to date before the first prompt.

Claude Code starts the MCP server in parallel with this hook and holds the first prompt
until the hook finishes. The server's own `uv run` (.mcp.json) waits for the hook's sync
and starts once the environment is ready; without the hook, a new or stale environment
could still be installing when /i18n-explore forks the explorer, which then fails with
"zero tools". Standard library only: it runs before the environment exists.

After an install or an update (a new uv.lock), the hook also:
- installs the full Chromium build that the locked Playwright version drives (the run
  uses it headless or headed), so nobody has to match the browser build to the Playwright
  version by hand;
- compiles the environment's bytecode and imports the server once, so later server
  starts read warm, compiled files.
A stamp file in the environment records the uv.lock this was done for, so other session
starts only run the no-op sync. A failed step leaves no stamp, and the next start retries.

Downloads on a slow network: uv's read timeout is raised unless the user set one; the
hook's own timeout is in hooks.json. Connection timeouts keep their defaults, so a network
that blocks a download fails fast instead of holding every session start.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

STAMP = ".i18n-explorer-warm"
UV_HTTP_TIMEOUT = "120"  # seconds without data on a read; uv's default is 30


def environment(plugin_data: str) -> str:
    """The server's environment; .mcp.json sets UV_PROJECT_ENVIRONMENT to the same path."""
    return str(Path(plugin_data) / "venv")


def command(plugin_root: str) -> list[str]:
    """`uv sync` with the project options of the server's `uv run` in .mcp.json."""
    return ["uv", "sync", "--quiet", "--project", plugin_root, "--locked", "--no-dev"]


def in_environment(plugin_root: str, *args: str) -> list[str]:
    """Run a command in the server's environment, without syncing it again."""
    return ["uv", "run", "--quiet", "--project", plugin_root, "--no-sync", *args]


def install_browser(plugin_root: str) -> list[str]:
    """The full build: the server launches it headless and headed, the same way."""
    return in_environment(plugin_root, "playwright", "install", "--no-shell", "chromium")


def warm_up(plugin_root: str) -> list[str]:
    """Import the server in its environment; -P as in .mcp.json, so the working directory is not searched."""
    return in_environment(plugin_root, "python", "-P", "-c", "import i18n_explorer.server")


def lock_key(plugin_root: str) -> str:
    return hashlib.sha256((Path(plugin_root) / "uv.lock").read_bytes()).hexdigest()


def main() -> int:
    root = os.environ["CLAUDE_PLUGIN_ROOT"]
    venv = environment(os.environ["CLAUDE_PLUGIN_DATA"])
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=venv)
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


if __name__ == "__main__":
    sys.exit(main())
