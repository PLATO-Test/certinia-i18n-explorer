"""SessionStart hook: bring the MCP server's environment up to date before the first prompt.

The server's own `uv run` (.mcp.json) also syncs the environment, but on a new or stale
one that takes longer than Claude Code waits before /i18n-explore forks the explorer, and
the explorer then fails with "zero tools". Claude Code holds the first prompt until the
SessionStart hooks finish. Standard library only: it runs before the environment exists.

After an install or an update (a new uv.lock), the hook also compiles the environment's
bytecode and imports the server once, so the server's first start reads warm, compiled
files. The server only connects after the hook; a slow first start leaves a window in
which the explorer still starts without tools. A stamp file in the environment records
the uv.lock it was warmed for, so other session starts only run the no-op sync.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

STAMP = ".i18n-explorer-warm"


def environment(plugin_data: str) -> str:
    """The server's environment; .mcp.json sets UV_PROJECT_ENVIRONMENT to the same path."""
    return str(Path(plugin_data) / "venv")


def command(plugin_root: str) -> list[str]:
    """`uv sync` with the project options of the server's `uv run` in .mcp.json."""
    return ["uv", "sync", "--quiet", "--project", plugin_root, "--locked", "--no-dev"]


def warm_up(plugin_root: str) -> list[str]:
    """Import the server in its environment, without syncing it again."""
    return ["uv", "run", "--quiet", "--project", plugin_root, "--no-sync",
            "python", "-c", "import i18n_explorer.server"]


def lock_key(plugin_root: str) -> str:
    return hashlib.sha256((Path(plugin_root) / "uv.lock").read_bytes()).hexdigest()


def main() -> int:
    root = os.environ["CLAUDE_PLUGIN_ROOT"]
    venv = environment(os.environ["CLAUDE_PLUGIN_DATA"])
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=venv)
    stamp, key = Path(venv) / STAMP, lock_key(root)
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == key:
        return subprocess.run(command(root), env=env).returncode
    code = subprocess.run([*command(root), "--compile-bytecode"], env=env).returncode
    if code == 0:
        # PYTHONDONTWRITEBYTECODE, as in .mcp.json: the server's own package is in the plugin folder
        code = subprocess.run(warm_up(root), env=dict(env, PYTHONDONTWRITEBYTECODE="1"),
                              stdout=subprocess.DEVNULL).returncode
    if code == 0:
        stamp.write_text(key, encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
