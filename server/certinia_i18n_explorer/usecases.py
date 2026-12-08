"""Use cases: one per Markdown file, `usecases/<ID>.md` in the working folder (design §4).

A use case says, in free text, what the run does. Its front matter has one field, `role` (the
role of the run config the run acts as); its heading is `# <ID> <title>`; the body is the text
the agent follows. A run always starts on the home page, the language is the run's `--lang`,
and the agent always checks every kind of localization problem, so none of that is in the file.

    ---
    role: resource
    ---
    # UC-01 Create a timecard for the current week from an assignment

    Open Time Entry on the current week. ...

`start_run --usecase ID` reads it; the agent gets the body in the results of `start_run` and
`next_pass`. Check every use case of the working folder:

    uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.usecases check
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from .sf_auth import project_dir

FOLDER = "usecases"
SUFFIX = ".md"
USECASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
FIELDS = ("role",)
FRONT_MATTER = re.compile(r"---[ \t]*\n(.*?)\n---[ \t]*\n(.*)", re.DOTALL)
HEADING = re.compile(r"#[ \t]+(\S+)[ \t]+(\S.*)")


class UseCaseError(ValueError):
    """A use case cannot be used. The message names the file and what is wrong."""


@dataclass(frozen=True)
class UseCase:
    id: str
    title: str
    role: str
    body: str


def folder(base: Path | None = None) -> Path:
    return (base or project_dir()) / FOLDER


def _role(value: object, path: Path) -> str:
    """One role, or a list of one; several roles in one use case come later (act_as)."""
    roles = value if isinstance(value, list) else [value]
    for role in roles:
        if not isinstance(role, str) or not role.strip() or "\n" in role.strip():
            raise UseCaseError(f"{path}: role: expected a role name or a list of role names, got {value!r}")
    if not roles:
        raise UseCaseError(f"{path}: role: the list is empty; give the role the use case runs as")
    if len(roles) > 1:
        raise UseCaseError(f"{path}: role: a use case with several roles ({', '.join(roles)}) is not supported yet "
                           "(it needs act_as); give one role")
    return roles[0].strip()


def parse(text: str, path: Path) -> UseCase:
    """Validate the text of `path`: front matter with `role` only, `# <ID> <title>` with ID = the file
    name, then a body that is not empty."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    match = FRONT_MATTER.match(text)
    if not match:
        raise UseCaseError(f"{path}: expected a front matter first: a line '---', 'role: <role>', a line '---'")
    try:
        data = yaml.safe_load(match[1]) or {}  # only comments: nothing given
    except yaml.YAMLError as exc:
        raise UseCaseError(f"{path}: cannot read the front matter: {exc}") from None
    if not isinstance(data, dict):
        raise UseCaseError(f"{path}: the front matter must be 'role: <role>', got {data!r}")
    unknown = [str(k) for k in data if k not in FIELDS]
    if unknown:
        raise UseCaseError(f"{path}: unknown {', '.join(unknown)} in the front matter; the only field is role "
                           "(everything else goes in the text)")
    if "role" not in data:
        raise UseCaseError(f"{path}: missing role in the front matter")
    role = _role(data["role"], path)
    lines = match[2].strip("\n").split("\n")
    heading = HEADING.fullmatch(lines[0].strip()) if lines and lines[0].strip() else None
    if heading is None:
        raise UseCaseError(f"{path}: expected a heading '# <ID> <title>' after the front matter, "
                           f"got {lines[0].strip() if lines else ''!r}")
    if heading[1] != path.stem:
        raise UseCaseError(f"{path}: the heading's id {heading[1]!r} must equal the file name {path.stem!r}")
    body = "\n".join(lines[1:]).strip()
    if not body:
        raise UseCaseError(f"{path}: the text after the heading is empty; say what the use case does")
    return UseCase(id=heading[1], title=heading[2].strip(), role=role, body=body)


def read(path: Path) -> UseCase:
    try:
        text = path.read_text(encoding="utf-8-sig")  # files written on Windows may start with a BOM
    except (OSError, UnicodeDecodeError) as exc:
        raise UseCaseError(f"cannot read {path}: {exc}") from None
    return parse(text, path)


def available(base: Path | None = None) -> list[str]:
    root = folder(base)
    return sorted(p.stem for p in root.glob(f"*{SUFFIX}")) if root.is_dir() else []


def load(usecase_id: str, base: Path | None = None) -> UseCase:
    """The use case `usecases/<usecase_id>.md` of the working folder."""
    if not USECASE_ID.fullmatch(usecase_id or ""):
        raise UseCaseError(f"{usecase_id!r} is not a use case id (letters, digits, '_' and '-', for example UC-01)")
    path = folder(base) / f"{usecase_id}{SUFFIX}"
    if not path.is_file():
        known = ", ".join(available(base)) or "none"
        raise UseCaseError(f"there is no use case {usecase_id} ({path} not found); use cases: {known}")
    return read(path)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["check"]:
        print("usage: python -m certinia_i18n_explorer.usecases check", file=sys.stderr)
        return 2
    paths = sorted(folder().glob(f"*{SUFFIX}"))
    if not paths:
        print(f"no use cases in {folder()}", file=sys.stderr)
        return 1
    failed = 0
    for path in paths:
        try:
            usecase = read(path)
            print(f"ok     {usecase.id}: {usecase.title} (role {usecase.role})")
        except UseCaseError as exc:
            failed += 1
            print(f"error  {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
