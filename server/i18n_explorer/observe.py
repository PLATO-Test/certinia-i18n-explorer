"""What the explorer actually ran on: the agent, the models and the effort levels.

The server cannot see the model it is serving. When the explorer stops, a SubagentStop
hook (hooks/hooks.json) calls record_agent with three values from the hook input: the
agent type, the effort level in effect for the agent (both documented hook fields), and
the path of the agent's own transcript. The models and the per-response effort levels
are counted from that transcript. Its entry format is internal to Claude Code and
changes between versions, so a value that cannot be read is None, never an error, and
the transcript may not yet hold the last response when the hook runs.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

SOURCE = "subagent_stop_hook"
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
_WINDOWS_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def long_path(path: str, windows: bool = os.name == "nt") -> Path:
    """Transcript paths often pass 260 characters; on Windows, address them as \\\\?\\C:\\..."""
    if windows and _WINDOWS_DRIVE_PATH.match(path):
        return Path("\\\\?\\" + path.replace("/", "\\"))
    return Path(path).expanduser()


def read_transcript(path: Any) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    try:
        return long_path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _counts(values: dict[str, str]) -> dict[str, int] | None:
    return dict(Counter(values.values()).most_common()) or None


def usage(lines: Iterable[str]) -> tuple[dict[str, int] | None, dict[str, int] | None]:
    """API responses per model and per effort level. A response spans several entries."""
    models: dict[str, str] = {}
    efforts: dict[str, str] = {}
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message") if isinstance(entry, dict) and entry.get("type") == "assistant" else None
        if not isinstance(message, dict) or not isinstance(message.get("id"), str):
            continue
        model = message.get("model")
        if isinstance(model, str) and model and not model.startswith("<"):  # "<synthetic>": no API call
            models.setdefault(message["id"], model)
        level = entry.get("perTurnEffort", entry.get("effort"))
        if isinstance(level, str) and level:
            efforts.setdefault(message["id"], level)
    return _counts(models), _counts(efforts)


def observe(arguments: dict[str, Any], run_id: str, now: datetime) -> dict[str, Any] | None:
    """findings.json's `observed` block; None when the transcript belongs to another run."""
    text = read_transcript(arguments.get("agent_transcript_path"))
    if text is not None and run_id not in text:
        return None
    models, efforts = usage(text.splitlines()) if text else (None, None)
    agent = arguments.get("agent_type")
    level = arguments.get("effort_level")
    return {
        "source": SOURCE,
        "recorded_at": now.isoformat(),
        "agent_type": agent if isinstance(agent, str) and agent else None,
        "models": models,
        "effort_levels": efforts,
        "effort_at_stop": level if level in EFFORT_LEVELS else None,
    }
