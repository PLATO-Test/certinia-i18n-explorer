"""Parse the /i18n-explore argument string, and the presets the skills select.

The agent passes the user's arguments to start_run verbatim; they are parsed here,
deterministically, never by the model. /i18n-explore-quick, /i18n-explore-opus-low and
/i18n-explore-opus-medium add `--preset <name>` in front of them; the option is not
documented for users.
"""

import re
import shlex
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

from . import charters
from .budget import Limits
from .passes import BASELINE
from .sf_lang import LangError, load_languages, parse_pair

DEFAULT_OUTPUT_DIR = "i18n-explorer-runs"
USAGE = ("/i18n-explore[-quick|-opus-low|-opus-medium] <base-url> | --charter ID | --role ROLE [--start PATH] "
         "[--lang LANGUAGE:LOCALE] [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] "
         "[--viewport WIDTHxHEIGHT]")
FLAGS = ("--max-tool-calls", "--max-screenshots", "--max-minutes", "--output-dir", "--headed", "--viewport",
         "--role", "--start", "--lang", "--charter")
BOOLEAN_FLAGS = ("--headed",)
DEFAULT_VIEWPORT = (1920, 1080)
DEFAULT_START = "/lightning/page/home"  # a Salesforce run (--role) starts here
VIEWPORT_MIN = (320, 240)
VIEWPORT_MAX = (3840, 2160)  # screenshots of a larger viewport cost the model too much


@dataclass(frozen=True)
class Preset:
    agent: str  # the agent's name in agents/; Claude Code calls it certinia-i18n-explorer:<agent>
    model: str
    effort: str


# Must match the agents' frontmatter (a test checks it); the server cannot see which
# model and effort level the agent actually runs on (see observe.py).
PRESETS = {
    "default": Preset(agent="explorer", model="claude-sonnet-5-5", effort="high"),
    "quick": Preset(agent="explorer-quick", model="claude-sonnet-5-5", effort="medium"),
    "opus-low": Preset(agent="explorer-opus-low", model="claude-opus-5-5", effort="low"),
    "opus-medium": Preset(agent="explorer-opus-medium", model="claude-opus-5-5", effort="medium"),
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
    headed: bool = False
    viewport: tuple[int, int] = DEFAULT_VIEWPORT
    # A Salesforce run: the role of the run config (config/run.yaml) and the path it starts at.
    # base_url is then empty; the server builds it from the run config's instance URL.
    role: str | None = None
    start_path: str = DEFAULT_START
    # Two passes (EN baseline, then this language), as <LanguageLocaleKey>:<LocaleSidKey>, e.g. fr:fr_CA.
    # None: one pass, the user's language untouched.
    lang: str | None = None
    # The charter of the run (charters/<ID>.yaml in the working folder); it sets role and start_path.
    charter: charters.Charter | None = None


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


def _viewport(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d+)\s*[x×]\s*(\d+)\s*", value, re.IGNORECASE)
    if not match:
        raise OptionsError(f"--viewport expects WIDTHxHEIGHT, for example 1366x768, got {value!r}")
    size = (int(match[1]), int(match[2]))
    if not all(low <= n <= high for n, low, high in zip(size, VIEWPORT_MIN, VIEWPORT_MAX)):
        raise OptionsError(f"--viewport must be between {VIEWPORT_MIN[0]}x{VIEWPORT_MIN[1]} and "
                           f"{VIEWPORT_MAX[0]}x{VIEWPORT_MAX[1]}, got {value}")
    return size


def check_lang(spec: str) -> str:
    """`<language>[:<locale>]` of languages.yaml, returned as `<language>:<locale>`."""
    try:
        languages = load_languages()
        pair = parse_pair(spec, languages)
        if pair.language not in languages:
            raise LangError(f"'{pair.language}' is not in languages.yaml; languages: {', '.join(languages)}")
        if pair.language == parse_pair(BASELINE, languages).language:
            raise LangError(f"{pair} is the language of the baseline of the first pass; give the language to compare it with")
    except LangError as exc:
        raise OptionsError(f"--lang: {exc}") from None
    return str(pair)


def check_base_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise OptionsError(f"the base URL must start with http:// or https://, got {url!r}")
    return url


def _charter(charter_id: str, load: Callable[[str], charters.Charter]) -> charters.Charter:
    try:
        return load(charter_id)
    except charters.CharterError as exc:
        raise OptionsError(f"--charter: {exc}") from None


def parse(arguments: str, load_charter: Callable[[str], charters.Charter] = charters.load) -> RunOptions:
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
            if name in BOOLEAN_FLAGS:
                if eq:
                    raise OptionsError(f"{name} takes no value")
                values[name] = ""
            elif eq:
                values[name] = inline
            else:
                if i + 1 >= len(tokens):
                    raise OptionsError(f"{name} needs a value")
                i += 1
                values[name] = tokens[i]
        else:
            positional.append(token)
        i += 1
    role = values.get("--role")
    charter = _charter(values["--charter"], load_charter) if "--charter" in values else None
    if charter is not None:
        if positional:
            raise OptionsError(f"--charter opens Salesforce from the run config; leave out the URL {positional[0]}")
        for flag, given, own in (("--role", role, charter.role), ("--start", values.get("--start"), charter.start)):
            if given is not None and given.strip() != own:
                raise OptionsError(f"{flag} {given} conflicts with charter {charter.id}, which sets {own}; "
                                   f"leave out {flag}")
        role = charter.role
    if role is not None:
        if not role.strip():
            raise OptionsError("--role must not be empty")
        if positional:
            raise OptionsError(f"--role opens Salesforce from the run config; leave out the URL {positional[0]}")
    elif "--start" in values or "--lang" in values:
        raise OptionsError(f"{'--start' if '--start' in values else '--lang'} needs --role or --charter")
    elif not positional:
        raise OptionsError("the base URL is missing (or pass --role ROLE for a Salesforce run)")
    start_path = values.get("--start", charter.start if charter else DEFAULT_START)
    if not start_path.startswith("/"):
        raise OptionsError(f"--start expects a path starting with '/', got {start_path!r}")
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
    return RunOptions(base_url=check_base_url(positional[0]) if role is None else "", limits=limits,
                      output_dir=output_dir, preset=preset, headed="--headed" in values,
                      viewport=_viewport(values["--viewport"]) if "--viewport" in values else DEFAULT_VIEWPORT,
                      role=role.strip() if role is not None else None, start_path=start_path,
                      lang=check_lang(values["--lang"]) if "--lang" in values else None, charter=charter)
