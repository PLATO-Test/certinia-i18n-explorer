"""Use cases: one per Markdown file, `usecases/<ID>.md` in the working folder (design §4).

A use case says, in free text, what the run does. Its front matter has one field, `role` (the
role of the run config the run acts as); its heading is `# <ID> <title>`; the body is the text
the agent follows. A run always starts on the home page, the language is the run's `--lang`,
and the agent always checks every kind of localization problem, so none of that is in the file.

    ---
    role: staff
    ---
    # UC-01 Create a timecard for the current week from an assignment

    Open Time Entry on the current week. ...

`start_run --usecase ID` reads it; the agent gets the body in the results of `start_run` and
`next_pass`. Check every use case of the working folder:

    uv run --project $plugin python -m certinia_i18n_explorer.usecases check

The people who write use cases are testers, not developers. An error message says, in plain words
(never "front matter", "YAML" or a Python repr), what is wrong in which file and line, what was found
and what to write instead, so that they can fix the file alone. One message may name several problems
of one file: the role lines and the heading are checked apart.
"""

from __future__ import annotations

import difflib
import re
import sys
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

import yaml

from .sf_auth import mask_tokens, project_dir

FOLDER = "usecases"
SUFFIX = ".md"
USECASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
FIELDS = ("role",)
FRONT_MATTER = re.compile(r"---[ \t]*\n(?:(.*?)\n)?---[ \t]*(?:\n|\Z)(.*)", re.DOTALL)
DASHES = re.compile(r"---[ \t]*")
HEADING = re.compile(r"#[ \t]+(\S+)[ \t]+(\S.*)")
EXAMPLE_ROLE = "staff"
SHOWN = 80  # a line of the file is shown up to this many characters


class UseCaseError(ValueError):
    """A use case cannot be used. The message names the file and what is wrong, and how to fix it."""


@dataclass(frozen=True)
class UseCase:
    id: str
    title: str
    role: str
    body: str


def folder(base: Path | None = None) -> Path:
    return (base or project_dir()) / FOLDER


def indent(text: str, prefix: str) -> str:
    """`text` with every line after the first that is not empty indented by `prefix`."""
    first, *rest = text.split("\n")
    return "\n".join([first, *(prefix + line if line else "" for line in rest)])


def _shown(line: str) -> str:
    line = mask_tokens(line.strip())  # before the cut: half a token is not recognized
    return line if len(line) <= SHOWN else line[:SHOWN - 3] + "..."


def _top(name: str) -> str:
    return f"\n\n    ---\n    role: {EXAMPLE_ROLE}\n    ---\n    # {name} <title>"


def _error(path: Path, problems: list[str]) -> UseCaseError:
    if len(problems) == 1:
        return UseCaseError(f"{path}: {problems[0]}")
    items = "\n".join("- " + indent(p, "  ") for p in problems)
    return UseCaseError(f"{path} has {len(problems)} problems:\n{items}")


def _name_problem(name: str) -> str | None:
    if USECASE_ID.fullmatch(name):
        return None
    better = re.sub(r"[^A-Za-z0-9_-]+", "_", name).lstrip("_-")[:60].rstrip("_-") or "UC-01"
    return (f"the file name `{name}{SUFFIX}` may have only letters, digits, `_` and `-` (no spaces or dots), up to 60 characters. "
            f"Rename the file, for example to `{better}{SUFFIX}`, and change its heading to `# {better} <title>`.")


def _no_dashes(text: str, name: str) -> str:
    """The file does not start with `---`, a role, `---`."""
    lines = text.split("\n")
    if not text.strip():
        return (f"the file is empty. Write it like this:{_top(name)}\n\n    <what the run does, in plain words>")
    if not lines[0].strip() and DASHES.fullmatch(text.lstrip().split("\n")[0]):
        return "the file must start with the line `---`, but it starts with empty lines: delete them."
    if DASHES.fullmatch(lines[0]):
        return f"the file starts with `---`, but the second line `---`, after the role, is missing. Write:{_top(name)}"
    return (f"the file must start with the role, between two lines `---`; its first line is now "
            f"`{_shown(lines[0])}`. Write the top of the file like this:{_top(name)}")


def _role(block: str) -> tuple[str | None, str | None]:
    """The role of the lines between the two `---` lines, or the problem with them."""
    lines = [line.strip() for line in block.split("\n") if line.strip()]
    example = f"for example `role: {EXAMPLE_ROLE}`"
    try:
        data = yaml.safe_load(block) or {}  # only comments: nothing given
    except yaml.YAMLError:
        data = None
    if not isinstance(data, dict):
        return None, (f"between the two lines `---` at the top there must be one line `role: <role>`, {example}; "
                      f"it is now `{_shown(' / '.join(lines))}`.")
    if not data:
        return None, f"there is no line `role: <role>` between the two lines `---` at the top: add one, {example}."
    unknown = [str(k) for k in data if k not in FIELDS]
    near = [k for k in unknown if k.strip().lower() in ("role", "roles")]
    if near and "role" not in data:
        how = "without the s" if near[0].strip().lower() == "roles" else "in small letters"
        return None, f"write `role:`, {how}, not `{near[0]}:`."
    if unknown:
        listed = ", ".join(f"`{k}:`" for k in unknown)
        also = f"; and add `role: {EXAMPLE_ROLE}`" if "role" not in data else ""
        return None, (f"only `role:` goes between the two lines `---` at the top: remove {listed} (the title goes in "
                      f"the heading, anything else in the text after it){also}.")
    value = data["role"]
    roles = value if isinstance(value, list) else [value]
    names = [r.strip() for r in roles if isinstance(r, str) and r.strip() and "\n" not in r.strip()]
    if len(names) == len(roles) > 1:
        return None, (f"`role:` names several roles ({', '.join(names)}), but a use case runs as one role: keep one, "
                      f"for example `role: {names[0]}`.")
    if len(names) == len(roles) == 1:
        return names[0], None
    line = next((ln for ln in lines if ln.startswith("role")), "role:")
    return None, f"`role:` must be followed by one role name, {example}; the line is now `{_shown(line)}`."


def _heading(rest: str, first_line: int, name: str) -> tuple[tuple[str, str] | None, str | None]:
    """(title, body) after the `---` lines, or the problem with them; `first_line` is the number of the first line."""
    lines = rest.split("\n")
    index = next((i for i, line in enumerate(lines) if line.strip()), None)
    if index is None:
        return None, (f"there is nothing after the two lines `---`: add the heading and the text, for example:\n\n"
                      f"    # {name} <title>\n\n    <what the run does, in plain words>")
    number, line = first_line + index, lines[index].strip()
    heading = HEADING.fullmatch(line)
    if heading and heading[1] == name:
        body = "\n".join(lines[index + 1:]).strip()
        if not body:
            return None, (f"there is only the heading, no text after it. Below line {number}, write what the run "
                          "does, in plain words: which tab to open, what to enter, what to save.")
        return (heading[2].strip(), body), None
    hashes = re.match(r"#*", line)[0]
    words = line[len(hashes):].split(None, 1)
    word = words[0] if words else ""
    bare = word.rstrip(":.,;")
    is_id = bool(USECASE_ID.fullmatch(bare)) and (bare == name or any(c.isdigit() for c in bare))
    title = (words[1].strip() if len(words) > 1 else "") if is_id else line[len(hashes):].strip()
    fixed = f"# {name} {title or '<title>'}"
    if not hashes:
        if is_id:
            return None, (f"line {number} must be the heading, with `# ` and the file name in front: it is now "
                          f"`{_shown(line)}`; write `{_shown(fixed)}`.")
        return None, (f"the first line after the two lines `---` (line {number}) must be the heading "
                      f"`# {name} <title>`; it is now `{_shown(line)}`. Add the heading above it.")
    if is_id and bare != name:
        found = f"\n    file name: {name}{SUFFIX}\n    heading:   {_shown(line)}\n\n"
        rename = (f", or rename the file to `{bare}{SUFFIX}` and run it with `--usecase {bare}`"
                  if hashes == "#" and line[1:2] in (" ", "\t") and title else "")
        return None, (f"the heading on line {number} must start with the file name, and it does not:\n{found}"
                      f"Change the heading to `{_shown(fixed)}`{rename}.")
    reasons = []
    if len(hashes) > 1:
        reasons.append(f"it starts with `{hashes}`, and a heading needs one `#`")
    elif word and line[1:2] not in (" ", "\t"):
        reasons.append("it needs a space after `#`")
    if bare == name and word != name:
        reasons.append(f"remove the `{word[len(name):]}` after {name}")
    if not is_id:
        reasons.append(f"it must start with the file name, {name}")
    if not title:
        reasons.append(f"it has no title after {name}")
        fixed = f"# {name} <a short title>"
    return None, f"the heading on line {number} is `{_shown(line)}`: {'; '.join(reasons)}. Write `{_shown(fixed)}`."


def parse(text: str, path: Path) -> UseCase:
    """Validate the text of `path`: front matter with `role` only, `# <ID> <title>` with ID = the file
    name, then a body that is not empty."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    name = path.stem
    problems = []
    name_problem = _name_problem(name)
    if name_problem:
        problems.append(name_problem)
    match = FRONT_MATTER.match(text)
    if not match:
        raise _error(path, [*problems, _no_dashes(text, name if not name_problem else "UC-01")])
    role, role_problem = _role(match[1] or "")
    if role_problem:
        problems.append(role_problem)
    parts, heading_problem = (None, None) if name_problem else \
        _heading(match[2], text[:match.start(2)].count("\n") + 1, name)
    if heading_problem:
        problems.append(heading_problem)
    if problems:
        raise _error(path, problems)
    return UseCase(id=name, title=parts[0], role=role, body=parts[1])


def read(path: Path) -> UseCase:
    try:
        text = path.read_text(encoding="utf-8-sig")  # files written on Windows may start with a BOM
    except UnicodeDecodeError:
        raise UseCaseError(f"{path}: cannot read the file: save it as UTF-8 text (in Notepad: Save as, "
                           "Encoding UTF-8).") from None
    except OSError as exc:
        raise UseCaseError(f"{path}: cannot read the file: {exc.strerror or exc}") from None
    return parse(text, path)


def files(base: Path | None = None) -> list[Path]:
    root = folder(base)
    return sorted(root.glob(f"*{SUFFIX}")) if root.is_dir() else []


def available(base: Path | None = None) -> list[str]:
    return [p.stem for p in files(base)]


def _listed(names: list[str]) -> str:
    return ", ".join(names[:20]) + (", ..." if len(names) > 20 else "")


def _bad_name(given: str, root: Path, names: list[str]) -> str | None:
    """The rename message for a file whose name cannot be a use case name, if `given` names it (or its first word)."""
    for name in names:
        if not USECASE_ID.fullmatch(name) and given and (name.lower() == given.lower() or
                                                         name.lower().startswith(given.lower() + " ")):
            return f"{root / (name + SUFFIX)}: {_name_problem(name)}"
    return None


def _bad_id(given: str, root: Path, names: list[str]) -> str:
    bad = _bad_name(given.strip(), root, names)
    if bad:
        return bad
    names = [n for n in names if USECASE_ID.fullmatch(n)]
    there = f" Use cases in {root}: {_listed(names)}." if names else ""
    if not given.strip():
        return f"give the name of a use case file, without `.md`, for example `--usecase UC-01`.{there}"
    raw = given.strip()
    last = PureWindowsPath(raw).name  # PureWindowsPath: both / and \ separate folders
    has_folder, has_md = last != raw, last.lower().endswith(SUFFIX)
    name = last[:-len(SUFFIX)] if has_md else last
    if (has_folder or has_md) and name:
        left_out = " and ".join(x for x, cut in (("the folder", has_folder), ("`.md`", has_md)) if cut)
        return f"type only the use case's name, without {left_out}: `--usecase {name}`."
    return f"`{given}` is not a use case name: a name has only letters, digits, `_` and `-` (no spaces).{there}"


def _not_found(given: str, root: Path, names: list[str]) -> str:
    bad = _bad_name(given, root, names)
    if bad:
        return bad
    unusable = [n + SUFFIX for n in names if not USECASE_ID.fullmatch(n)]
    names = [n for n in names if USECASE_ID.fullmatch(n)]
    if not root.is_dir():
        return (f"there is no folder `{FOLDER}` in {root.parent}. Start Claude Code in your working folder, or run "
                f"/i18n-setup there: it creates {Path(FOLDER, 'UC-01' + SUFFIX)}.")
    if unusable:
        renames = (f" These file names cannot be used (only letters, digits, `_` and `-`), rename them: "
                   f"{', '.join(unusable)}.")
    else:
        renames = ""
    if not names:
        return f"there are no use case files in {root}: write {given}{SUFFIX} there.{renames}"
    text = f"there is no file {given}{SUFFIX} in {root}."
    other = sorted(p.name for p in root.iterdir() if p.is_file() and p.suffix.lower() != SUFFIX
                   and p.name.lower().startswith(given.lower() + "."))
    if other:
        text += (f" There is {other[0]}: rename it to {given}{SUFFIX} (Windows may hide the end of a file name, "
                 "such as .txt).")
    same = [n for n in names if n.lower() == given.lower()]
    close = same or [next(n for n in names if n.lower() == c)
                     for c in difflib.get_close_matches(given.lower(), [n.lower() for n in names], n=1, cutoff=0.75)]
    if same:
        text += f" Did you mean `--usecase {same[0]}`? Type the name with the same capital letters as the file name."
    elif close:
        text += f" Did you mean `--usecase {close[0]}`?"
    return text + f" Use cases there: {_listed(names)}.{renames}"


def load(usecase_id: str, base: Path | None = None) -> UseCase:
    """The use case `usecases/<usecase_id>.md` of the working folder."""
    root, given = folder(base), usecase_id or ""
    names = available(base)
    if not USECASE_ID.fullmatch(given):
        raise UseCaseError(_bad_id(given, root, names))
    if given not in names:  # not path.is_file(): on Windows that ignores the case of the letters
        raise UseCaseError(_not_found(given, root, names))
    return read(root / f"{given}{SUFFIX}")


def role_not_in_config(path: Path, role: str, roles: list[str]) -> str:
    """The message for a use case whose role is not a role of config/run.yaml."""
    return (f"{path}: the role `{role}` is not in config/run.yaml, whose roles are {', '.join(roles)}. Change the "
            f"line `role: {role}` to one of them, for example `role: {roles[0] if roles else EXAMPLE_ROLE}`.")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["check"]:
        print("usage: python -m certinia_i18n_explorer.usecases check", file=sys.stderr)
        return 2
    paths = files()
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
            print("error  " + indent(str(exc), " " * 7))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
