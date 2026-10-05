"""Parse the /i18n-explore argument string, and the presets the skills select.

The agent passes the user's arguments to start_run verbatim; they are parsed here,
deterministically, never by the model. /i18n-explore-quick adds `--preset quick` in
front of them; the option is not documented for users.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from urllib.parse import urlsplit

from .budget import Limits

DEFAULT_OUTPUT_DIR = "i18n-explorer-runs"
USAGE = ("/i18n-explore[-quick] <base-url> [--max-tool-calls N] [--max-screenshots N] "
         "[--max-minutes N] [--output-dir DIR]")
FLAGS = ("--max-tool-calls", "--max-screenshots", "--max-minutes", "--output-dir")


@dataclass(frozen=True)
class Preset:
    agent: str  # the agent's name in agents/; Claude Code calls it i18n-explorer:<agent>
    model: str
    effort: str


# Must match the agents' frontmatter (a test checks it); the server cannot see which
# model and effort level the agent actually runs on (see observe.py).
PRESETS = {
    "default": Preset(agent="explorer", model="claude-sonnet-5-5", effort="high"),
    "quick": Preset(agent="explorer-quick", model="claude-sonnet-5-5", effort="medium"),
}
DEFAULT_PRESET = "default"


class OptionsError(ValueError):
    """Invalid arguments, worded for the user."""


@dataclass(frozen=True)
class RunOptions:
    base_url: str
    limits: Limits
    output_dir: str = DEFAULT_OUTPUT_DIR
    preset: str = DEFAULT_PRESET


def _positive_int(flag: str, value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise OptionsError(f"{flag} expects a whole number, got {value!r}") from None
    if number <= 0:
        raise OptionsError(f"{flag} must be greater than 0, got {number}")
    return number


def _positive_float(flag: str, value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise OptionsError(f"{flag} expects a number, got {value!r}") from None
    if not number > 0 or number == float("inf"):
        raise OptionsError(f"{flag} must be greater than 0, got {value}")
    return number


def check_base_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise OptionsError(f"the base URL must start with http:// or https://, got {url!r}")
    return url


def parse(arguments: str) -> RunOptions:
    try:
        tokens = shlex.split(arguments or "")
    except ValueError as exc:
        raise OptionsError(f"cannot parse the arguments: {exc}") from None
    defaults = Limits()
    values: dict[str, str] = {}
    positional: list[str] = []
    flags = (*FLAGS, "--preset")
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.startswith("--"):
            name, eq, inline = token.partition("=")
            if name not in flags:
                raise OptionsError(f"unknown option {name}; valid options: {', '.join(FLAGS)}")
            if name in values:
                raise OptionsError(f"{name} is given more than once")
            if eq:
                values[name] = inline
            else:
                if i + 1 >= len(tokens):
                    raise OptionsError(f"{name} needs a value")
                i += 1
                values[name] = tokens[i]
        else:
            positional.append(token)
        i += 1
    if not positional:
        raise OptionsError("the base URL is missing")
    if len(positional) > 1:
        raise OptionsError(f"expected one base URL, got {len(positional)}: {' '.join(positional)}")
    limits = Limits(
        max_tool_calls=_positive_int("--max-tool-calls", values["--max-tool-calls"])
        if "--max-tool-calls" in values else defaults.max_tool_calls,
        max_screenshots=_positive_int("--max-screenshots", values["--max-screenshots"])
        if "--max-screenshots" in values else defaults.max_screenshots,
        max_minutes=_positive_float("--max-minutes", values["--max-minutes"])
        if "--max-minutes" in values else defaults.max_minutes,
    )
    output_dir = values.get("--output-dir", DEFAULT_OUTPUT_DIR)
    if not output_dir.strip():
        raise OptionsError("--output-dir must not be empty")
    preset = values.get("--preset", DEFAULT_PRESET)
    if preset not in PRESETS:
        raise OptionsError(f"unknown preset {preset!r}; presets: {', '.join(PRESETS)}")
    return RunOptions(base_url=check_base_url(positional[0]), limits=limits, output_dir=output_dir,
                      preset=preset)
