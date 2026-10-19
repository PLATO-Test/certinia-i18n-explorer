"""Startup markers: how the SessionStart hook knows that this session's server is ready.

A forked skill gets the tools of the servers that were connected when its prompt was
dequeued, and Claude Code holds the first prompt until the SessionStart hooks finish; its
own wait for an `alwaysLoad` server ends after 5 s. So hooks/sync_venv.py, after its sync,
waits until the server of the same session has answered tools/list. The markers are files
in ${CLAUDE_PLUGIN_DATA}/ready/, named after the session (CLAUDE_CODE_SESSION_ID):
- `<session>.starting`: the server process has started (written before the heavy imports);
- `<session>.ready`: the server has answered its first tools/list.
The server removes them when it exits. Standard library only: __main__ writes the first
marker before anything else is imported. hooks/sync_venv.py repeats the names; a test
keeps them equal.
"""

from __future__ import annotations

import atexit
import os
import re
from pathlib import Path

READY_DIR = "ready"
STARTING = ".starting"
READY = ".ready"
SESSION_ID = re.compile(r"[A-Za-z0-9-]{1,100}")

_marked: set[str] = set()


def marker(suffix: str) -> Path | None:
    """This session's marker file, or None outside a Claude Code plugin session."""
    data, session = os.environ.get("CLAUDE_PLUGIN_DATA"), os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not data or not SESSION_ID.fullmatch(session):
        return None
    return Path(data) / READY_DIR / f"{session}{suffix}"


def mark(suffix: str) -> None:
    """Write the marker once per process. Never keeps the server from starting."""
    path = marker(suffix)
    if path is None or suffix in _marked:
        return
    _marked.add(suffix)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        return
    atexit.register(path.unlink, missing_ok=True)
