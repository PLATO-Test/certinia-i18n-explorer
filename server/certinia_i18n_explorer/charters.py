"""Charters: one test scenario per YAML file, `charters/<ID>.yaml` in the working folder (design §4).

A charter is the frame of a run: under which role it runs, where it starts, what to do, what to look
at and what to leave alone. `start_run --charter ID` reads it; the agent gets its text in the results
of `start_run` and `next_pass`. Check every charter of the working folder:

    uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.charters check
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from .sf_auth import project_dir

FOLDER = "charters"
CHARTER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
LINE_FIELDS = ("id", "title", "role", "start")  # one line of text each
TEXT_FIELDS = ("goal", "focus", "out_of_scope")  # a text, or a list of items
FIELDS = (*LINE_FIELDS, *TEXT_FIELDS)


class CharterError(ValueError):
    """A charter cannot be used. The message names the file and the field."""


@dataclass(frozen=True)
class Charter:
    id: str
    title: str
    role: str
    start: str
    goal: str
    focus: str
    out_of_scope: str


def folder(base: Path | None = None) -> Path:
    return (base or project_dir()) / FOLDER


def _text(value: object, where: str) -> str:
    """A non-empty string, or a list of them (shown as `- item` lines)."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list) and value:
        for n, item in enumerate(value, 1):
            if isinstance(item, dict):  # `- Names: they are data` is a mapping in YAML
                raise CharterError(f"{where}: item {n} is read as a mapping {item!r}; quote an item that "
                                   "contains ': '")
            if not isinstance(item, str) or not item.strip():
                raise CharterError(f"{where}: item {n}: expected a non-empty text, got {item!r}")
        return "\n".join(f"- {v.strip()}" for v in value)
    raise CharterError(f"{where}: expected a non-empty text or a list of non-empty texts, got {value!r}")


def parse(data: object, path: Path) -> Charter:
    """Validate the YAML of `path`: every field present, nothing else, id = the file name."""
    if not isinstance(data, dict):
        raise CharterError(f"{path}: expected a mapping of the fields {', '.join(FIELDS)}")
    unknown = [str(k) for k in data if k not in FIELDS]
    missing = [k for k in FIELDS if k not in data]
    if unknown or missing:
        parts = ([f"missing {', '.join(missing)}"] if missing else []) + \
                ([f"unknown {', '.join(unknown)}"] if unknown else [])
        raise CharterError(f"{path}: {'; '.join(parts)}; the fields are {', '.join(FIELDS)}")
    values: dict[str, str] = {}
    for name in LINE_FIELDS:
        value = data[name]
        if not isinstance(value, str) or not value.strip() or "\n" in value.strip():
            raise CharterError(f"{path}: {name}: expected one line of text, got {value!r}")
        values[name] = value.strip()
    for name in TEXT_FIELDS:
        values[name] = _text(data[name], f"{path}: {name}")
    if values["id"] != path.stem:
        raise CharterError(f"{path}: id {values['id']!r} must equal the file name {path.stem!r}")
    if not values["start"].startswith("/"):
        raise CharterError(f"{path}: start: expected a path starting with '/', got {values['start']!r}")
    return Charter(**values)


def read(path: Path) -> Charter:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CharterError(f"cannot read {path}: {exc}") from None
    return parse(data, path)


def available(base: Path | None = None) -> list[str]:
    root = folder(base)
    return sorted(p.stem for p in root.glob("*.yaml")) if root.is_dir() else []


def load(charter_id: str, base: Path | None = None) -> Charter:
    """The charter `charters/<charter_id>.yaml` of the working folder."""
    if not CHARTER_ID.fullmatch(charter_id or ""):
        raise CharterError(f"{charter_id!r} is not a charter id (letters, digits, '_' and '-', for example TS-01)")
    path = folder(base) / f"{charter_id}.yaml"
    if not path.is_file():
        known = ", ".join(available(base)) or "none"
        raise CharterError(f"there is no charter {charter_id} ({path} not found); charters: {known}")
    return read(path)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["check"]:
        print("usage: python -m certinia_i18n_explorer.charters check", file=sys.stderr)
        return 2
    paths = sorted(folder().glob("*.yaml"))
    if not paths:
        print(f"no charters in {folder()}", file=sys.stderr)
        return 1
    failed = 0
    for path in paths:
        try:
            charter = read(path)
            print(f"ok     {charter.id}: {charter.title} (role {charter.role}, start {charter.start})")
        except CharterError as exc:
            failed += 1
            print(f"error  {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
