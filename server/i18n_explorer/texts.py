"""The texts the agent reads through the server: tool descriptions and result templates."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

TEXTS_FILE = Path(__file__).parent / "texts" / "tools.yaml"


@dataclass(frozen=True)
class Texts:
    tools: dict[str, str]
    messages: dict[str, Any]

    def msg(self, name: str, /, **kwargs: Any) -> str:
        return self.messages[name].format(**kwargs)


@cache
def load_texts() -> Texts:
    data = yaml.safe_load(TEXTS_FILE.read_text(encoding="utf-8"))
    return Texts(tools=dict(data["tools"]), messages=dict(data["messages"]))
