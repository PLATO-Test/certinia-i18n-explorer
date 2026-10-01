"""SessionStart hook: bring the MCP server's environment up to date before the first prompt.

The server's own `uv run` (.mcp.json) also syncs the environment, but on a new or stale
one that takes longer than Claude Code waits before /i18n-explore forks the explorer, and
the explorer then fails with "zero tools". Claude Code holds the first prompt until the
SessionStart hooks finish. Standard library only: it runs before the environment exists.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def environment(plugin_data: str) -> str:
    """The server's environment; .mcp.json sets UV_PROJECT_ENVIRONMENT to the same path."""
    return str(Path(plugin_data) / "venv")


def command(plugin_root: str) -> list[str]:
    """`uv sync` with the project options of the server's `uv run` in .mcp.json."""
    return ["uv", "sync", "--quiet", "--project", plugin_root, "--locked", "--no-dev"]


def main() -> int:
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=environment(os.environ["CLAUDE_PLUGIN_DATA"]))
    return subprocess.run(command(os.environ["CLAUDE_PLUGIN_ROOT"]), env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
