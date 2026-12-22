"""Use cases: reading and validation, the --usecase option, and the use case in the results and outputs."""

import json
import re
from pathlib import Path

import pytest

from certinia_i18n_explorer import usecases
from certinia_i18n_explorer.options import OptionsError, parse
from certinia_i18n_explorer.usecases import UseCase, UseCaseError
from sfdoubles import PsaOrg, call_ok, make_session, result_text, run

VALID = """\
---
role: staff
---
# UC-01 Create a timecard for the current week from an assignment

Open Time Entry on the current week. Use Create from Assignments.
Enter 8 hours Monday to Friday. Save. Do not submit.
"""

USECASE = UseCase(id="UC-01", title="Create a timecard", role="staff", body="Enter 8 hours.\nSave.")


def write(tmp_path, name, text, encoding="utf-8"):
    folder = tmp_path / "usecases"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.md").write_bytes(text.encode(encoding))


# -- reading and validation -------------------------------------------------------
def test_a_valid_use_case(tmp_path):
    write(tmp_path, "UC-01", VALID)
    usecase = usecases.load("UC-01", tmp_path)
    assert (usecase.id, usecase.title, usecase.role) == \
        ("UC-01", "Create a timecard for the current week from an assignment", "staff")
    assert usecase.body == ("Open Time Entry on the current week. Use Create from Assignments.\n"
                            "Enter 8 hours Monday to Friday. Save. Do not submit.")


def test_a_file_written_on_windows_reads_the_same(tmp_path):
    write(tmp_path, "UC-01", VALID.replace("\n", "\r\n"), encoding="utf-8-sig")  # CRLF and a BOM
    assert usecases.load("UC-01", tmp_path) == usecases.parse(VALID, tmp_path / "usecases" / "UC-01.md")


def test_a_role_list_of_one_is_one_role(tmp_path):
    write(tmp_path, "UC-01", VALID.replace("role: staff", "role: [staff]"))
    assert usecases.load("UC-01", tmp_path).role == "staff"


def test_sections_and_markdown_stay_in_the_body(tmp_path):
    write(tmp_path, "UC-01", VALID + "\n## Then\n\n- Requires: a Vacation assignment\n")
    assert usecases.load("UC-01", tmp_path).body.endswith("## Then\n\n- Requires: a Vacation assignment")


HEADING_LINE = "# UC-01 Create a timecard for the current week from an assignment"


def no_quotes_or_jargon(message):
    """What testers read: no "front matter", "YAML", "stem", and no Python repr quotes."""
    lowered = message.lower()
    assert "front matter" not in lowered and "yaml:" not in lowered and "stem" not in lowered
    assert not re.search(r"'[^'\s]+'", message), message


# (the file's text, what the message must say: the problem and the fix)
INVALID = {
    "no --- lines": (VALID.split("---\n", 2)[2],
                     r"must start with the role, between two lines `---`; its first line is now `# UC-01 Create.*`"
                     r"\. Write the top of the file like this:\n\n    ---\n    role: staff\n    ---\n    # UC-01 <title>"),
    "role without --- lines": ("role: staff\n" + VALID.split("---\n", 2)[2], "its first line is now `role: staff`"),
    "empty lines first": ("\n\n" + VALID, "must start with the line `---`, but it starts with empty lines: delete them"),
    "one --- line": (VALID.replace("---\n#", "#"), "the second line `---`, after the role, is missing"),
    "empty file": ("", r"the file is empty\. Write it like this:\n\n    ---\n    role: staff"),
    "--- lines but no role": (VALID.replace("role: staff\n", ""),
                              "there is no line `role: <role>` between the two lines `---` at the top: add one, "
                              "for example `role: staff`"),
    "only a comment": (VALID.replace("role: staff", "# nothing"), "there is no line `role: <role>`"),
    "capital Role": (VALID.replace("role:", "Role:"), "write `role:`, in small letters, not `Role:`"),
    "roles": (VALID.replace("role:", "roles:"), "write `role:`, without the s, not `roles:`"),
    "another field": (VALID.replace("role: staff", "role: staff\nstart: /lightning/page/home"),
                      r"only `role:` goes between the two lines `---` at the top: remove `start:` \(the title goes in "
                      r"the heading, anything else in the text after it\)\."),
    "a field instead of role": (VALID.replace("role: staff", "title: x"), "remove `title:`.*; and add `role: staff`"),
    "role = staff": (VALID.replace("role: staff", "role = staff"),
                     "there must be one line `role: <role>`, for example `role: staff`; it is now `role = staff`"),
    "a list": (VALID.replace("role: staff", "- staff"), "it is now `- staff`"),
    "unreadable": (VALID.replace("role: staff", "role: [unclosed"), r"it is now `role: \[unclosed`"),
    "several roles": (VALID.replace("role: staff", "role: [staff, manager]"),
                      r"`role:` names several roles \(staff, manager\), but a use case runs as one role: keep one, "
                      "for example `role: staff`"),
    "no role name": (VALID.replace("role: staff", "role:"),
                     "`role:` must be followed by one role name, for example `role: staff`; the line is now `role:`"),
    "an empty list": (VALID.replace("role: staff", "role: []"), r"the line is now `role: \[\]`"),
    "not a name": (VALID.replace("role: staff", "role: [staff, 3]"), "must be followed by one role name"),
    "nothing after the --- lines": (VALID.split("# UC-01")[0],
                                    r"nothing after the two lines `---`: add the heading and the text, for example:\n\n"
                                    r"    # UC-01 <title>"),
    "heading of another id": (VALID.replace("# UC-01 Create", "# UC-02 Create"),
                              r"the heading on line 4 must start with the file name, and it does not:\n\n"
                              r"    file name: UC-01\.md\n    heading:   # UC-02 Create a timecard.*\n\n"
                              r"Change the heading to `# UC-01 Create a timecard.*`, or rename the file to "
                              r"`UC-02\.md` and run it with `--usecase UC-02`\."),
    "## heading": (VALID.replace("# UC-01", "## UC-01"),
                   "the heading on line 4 is `## UC-01 Create.*`: it starts with `##`, and a heading needs one `#`. "
                   "Write `# UC-01 Create a timecard"),
    "no #": (VALID.replace("# UC-01", "UC-01"), "line 4 must be the heading, with `# ` and the file name in front: "
                                                "it is now `UC-01 Create.*`; write `# UC-01 Create"),
    "no space after #": (VALID.replace("# UC-01", "#UC-01"), "it needs a space after `#`. Write `# UC-01 Create"),
    "no title": (VALID.replace(HEADING_LINE, "# UC-01"),
                 "the heading on line 4 is `# UC-01`: it has no title after UC-01. Write `# UC-01 <a short title>`"),
    "a colon after the id": (VALID.replace("# UC-01 ", "# UC-01: "), "remove the `:` after UC-01. Write `# UC-01 Create"),
    "no id in the heading": (VALID.replace("# UC-01 ", "# "),
                             "it must start with the file name, UC-01. Write `# UC-01 Create a timecard"),
    "text but no heading": (VALID.replace(HEADING_LINE + "\n\n", ""),
                            "the first line after the two lines `---` .line 4. must be the heading `# UC-01 <title>`; "
                            "it is now `Open Time Entry.*`. Add the heading above it"),
    "only the heading": (VALID.split("\n\nOpen")[0] + "\n",
                         "there is only the heading, no text after it. Below line 4, write what the run does"),
    "two problems": (VALID.replace("role: staff", "role: [staff, manager]").replace("# UC-01", "## UC-01"),
                     r"UC-01\.md has 2 problems:\n- `role:` names several roles.*\n- the heading on line 4 is `##"),
    "two problems with an example": (VALID.replace("role: staff", "role: [a, b]").split("# UC-01")[0],
                                     r"has 2 problems:\n- `role:` names.*\n- there is nothing after the two lines "
                                     r"`---`: add the heading and the text, for example:\n\n      # UC-01 <title>\n\n"
                                     r"      <what the run does"),
}


@pytest.mark.parametrize("text, message", INVALID.values(), ids=INVALID.keys())
def test_an_invalid_use_case_says_what_is_wrong_and_how_to_fix_it(tmp_path, text, message):
    write(tmp_path, "UC-01", text)
    with pytest.raises(UseCaseError, match=message) as error:
        usecases.load("UC-01", tmp_path)
    assert str(error.value).startswith(str(tmp_path / "usecases" / "UC-01.md"))
    no_quotes_or_jargon(str(error.value))


def test_the_line_of_the_heading_counts_the_lines_above_it(tmp_path):
    write(tmp_path, "UC-01", VALID.replace("role: staff", "# who\nrole: staff").replace("# UC-01", "\n## UC-01"))
    with pytest.raises(UseCaseError, match="the heading on line 6 is `## UC-01"):
        usecases.load("UC-01", tmp_path)


def test_the_real_case_a_heading_of_another_id(tmp_path):
    write(tmp_path, "IF_L_TSE_ESS_01_001", VALID.replace("# UC-01", "# TC_L_TSE_ESS_01_001"))
    with pytest.raises(UseCaseError) as error:
        usecases.load("IF_L_TSE_ESS_01_001", tmp_path)
    assert "    file name: IF_L_TSE_ESS_01_001.md\n    heading:   # TC_L_TSE_ESS_01_001 Create a timecard" in \
        str(error.value)
    assert ("Change the heading to `# IF_L_TSE_ESS_01_001 Create a timecard for the current week from an assignment`, "
            "or rename the file to `TC_L_TSE_ESS_01_001.md` and run it with `--usecase TC_L_TSE_ESS_01_001`.") in \
        str(error.value)


def test_no_rename_is_offered_for_a_heading_that_is_not_a_file_name(tmp_path):
    write(tmp_path, "UC-01", VALID.replace("# UC-01", "# UC/01"))
    with pytest.raises(UseCaseError, match="Write `# UC-01 UC/01 Create") as error:
        usecases.load("UC-01", tmp_path)
    assert "rename the file" not in str(error.value) and "rename it" not in str(error.value)


def test_a_file_name_the_id_does_not_allow(tmp_path):
    write(tmp_path, "UC 01 (copy)", VALID)
    with pytest.raises(UseCaseError) as error:
        usecases.read(tmp_path / "usecases" / "UC 01 (copy).md")
    assert ("the file name `UC 01 (copy).md` may have only letters, digits, `_` and `-` (no spaces or dots), up to 60 "
            "characters. Rename the file, for example to `UC_01_copy.md`, and change its heading to "
            "`# UC_01_copy <title>`.") in str(error.value)
    no_quotes_or_jargon(str(error.value))


def test_a_file_that_is_not_utf8_says_how_to_save_it(tmp_path):
    write(tmp_path, "UC-01", VALID + "Caf\u00e9\n", encoding="cp1252")
    with pytest.raises(UseCaseError, match="save it as UTF-8 text"):
        usecases.load("UC-01", tmp_path)


def test_a_missing_use_case_lists_the_use_cases_there_are(tmp_path):
    write(tmp_path, "UC-01", VALID)
    with pytest.raises(UseCaseError, match=r"there is no file UC-09\.md in .*usecases\. Did you mean `--usecase UC-01`\? "
                                           r"Use cases there: UC-01\."):
        usecases.load("UC-09", tmp_path)
    with pytest.raises(UseCaseError, match=r"there is no file ZZZ\.md in .*usecases\. Use cases there: UC-01\.$"):
        usecases.load("ZZZ", tmp_path)
    with pytest.raises(UseCaseError, match="there is no folder `usecases` in .*elsewhere. Start Claude Code in your "
                                           "working folder, or run /i18n-setup there"):
        usecases.load("UC-01", tmp_path / "elsewhere")
    (tmp_path / "empty" / "usecases").mkdir(parents=True)
    with pytest.raises(UseCaseError, match=r"there are no use case files in .*usecases: write UC-01\.md there"):
        usecases.load("UC-01", tmp_path / "empty")


def test_a_missing_use_case_suggests_the_closest_name(tmp_path):
    write(tmp_path, "IF_L_TSE_ESS_01_001", VALID)
    write(tmp_path, "UC-01", VALID)
    with pytest.raises(UseCaseError, match="Did you mean `--usecase IF_L_TSE_ESS_01_001`"):
        usecases.load("TC_L_TSE_ESS_01_001", tmp_path)
    with pytest.raises(UseCaseError, match="Did you mean `--usecase UC-01`"):
        usecases.load("UC-1", tmp_path)


def test_the_name_must_have_the_capital_letters_of_the_file(tmp_path):
    """On Windows the file is found whatever the case; the name must still be the file's."""
    write(tmp_path, "UC-01", VALID)
    with pytest.raises(UseCaseError, match="Did you mean `--usecase UC-01`. Type the name with the same capital "
                                           "letters as the file name") as error:
        usecases.load("uc-01", tmp_path)
    assert "rename the file" not in str(error.value) and "rename it" not in str(error.value)


def test_a_file_saved_with_another_ending(tmp_path):
    (tmp_path / "usecases").mkdir()
    (tmp_path / "usecases" / "UC-02.md.txt").write_text(VALID, encoding="utf-8")
    write(tmp_path, "UC-01", VALID)
    with pytest.raises(UseCaseError, match=r"There is UC-02\.md\.txt: rename it to UC-02\.md \(Windows may hide"):
        usecases.load("UC-02", tmp_path)


@pytest.mark.parametrize("given, message", [
    ("UC-01.md", "type only the use case's name, without `.md`: `--usecase UC-01`."),
    (r"C:\i18n-work\usecases\UC-01.md", "without the folder and `.md`: `--usecase UC-01`."),
    ("usecases/UC-01", "without the folder: `--usecase UC-01`."),
    ("../config/run", "without the folder: `--usecase run`."),
    ("UC-01/../x", "without the folder: `--usecase x`."),
    ("a b", r"`a b` is not a use case name: a name has only letters, digits, `_` and `-` \(no spaces\)\. "
            r"Use cases in .*usecases: UC-01\."),
    (".hidden", "`.hidden` is not a use case name"),
    ("", r"give the name of a use case file, without `.md`, for example `--usecase UC-01`\."),
])
def test_a_use_case_id_is_never_a_path(tmp_path, given, message):
    write(tmp_path, "UC-01", VALID)
    with pytest.raises(UseCaseError, match=message) as error:
        usecases.load(given, tmp_path)
    no_quotes_or_jargon(str(error.value).replace("use case's", ""))


def test_a_file_name_with_a_space_given_to_usecase_says_to_rename_the_file(tmp_path):
    write(tmp_path, "UC 01", VALID)
    write(tmp_path, "UC-02", VALID.replace("UC-01", "UC-02"))
    for given in ("UC 01", "UC"):  # quoted, or the first word only
        with pytest.raises(UseCaseError, match=r"UC 01\.md: the file name `UC 01\.md` may have only letters.*Rename "
                                               r"the file, for example to `UC_01\.md`"):
            usecases.load(given, tmp_path)
    with pytest.raises(UseCaseError) as error:
        usecases.load("UC-09", tmp_path)
    assert str(error.value).endswith("Use cases there: UC-02. These file names cannot be used (only letters, digits, "
                                     "`_` and `-`), rename them: UC 01.md.")


def test_a_role_that_is_not_in_the_config():
    message = usecases.role_not_in_config(Path("usecases", "UC-01.md"), "ghost", ["staff", "manager"])
    assert message == (f"{Path('usecases', 'UC-01.md')}: the role `ghost` is not in config/run.yaml, whose roles are "
                       "staff, manager. Change the line `role: ghost` to one of them, for example `role: staff`.")


def test_the_check_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    assert usecases.main(["check"]) == 1 and "no use cases" in capsys.readouterr().err
    write(tmp_path, "UC-01", VALID)
    assert usecases.main(["check"]) == 0
    assert "ok     UC-01: Create a timecard for the current week from an assignment (role staff)" in \
        capsys.readouterr().out
    write(tmp_path, "UC-02", VALID)
    assert usecases.main(["check"]) == 1
    assert "error  " in capsys.readouterr().out
    assert usecases.main([]) == 2


def test_the_check_command_indents_a_message_of_several_lines(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    write(tmp_path, "UC-01", VALID.split("---\n", 2)[2])
    assert usecases.main(["check"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("error  ") and "UC-01.md: the file must start with the role" in lines[0]
    assert lines[1:] == ["", *(" " * 11 + line for line in ("---", "role: staff", "---", "# UC-01 <title>"))]


# -- the --usecase option -----------------------------------------------------------
def loader(usecase_id):
    if usecase_id != "UC-01":
        raise UseCaseError(f"there is no use case {usecase_id}")
    return USECASE


def test_the_use_case_sets_the_role():
    opts = parse("--usecase UC-01 --lang fr:fr_CA --max-tool-calls 120", loader)
    assert (opts.usecase, opts.role, opts.lang) == (USECASE, "staff", "fr:fr_CA")
    assert opts.limits.max_tool_calls == 120
    assert opts.base_url == ""  # the server builds it from the run config


def test_a_role_equal_to_the_use_case_is_accepted():
    assert parse("--usecase UC-01 --role staff", loader).role == "staff"


@pytest.mark.parametrize("arguments, message", [
    ("--usecase UC-01 --role manager", "--role manager conflicts with use case UC-01, which sets staff"),
    ("--usecase UC-01 https://site.example", "unexpected argument 'https://site.example'"),
    ("--usecase UC-09", "--usecase: there is no use case UC-09"),
    ("--usecase", "--usecase needs a value"),
    ("--usecase UC-01 --usecase UC-01", "--usecase is given more than once"),
    ("--usecase UC-01 --start /lightning/page/home", "unknown option --start"),
    ("--charter UC-01", "unknown option --charter"),
])
def test_invalid_usecase_options(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments, loader)


def test_a_run_without_use_case_keeps_role():
    opts = parse("--role staff")
    assert (opts.usecase, opts.role) == (None, "staff")


# -- the use case in the results and the outputs ----------------------------------
def test_the_agent_gets_the_use_case_at_start_and_at_next_pass(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    session.info.usecase = USECASE
    started = run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    assert "Use case UC-01: Create a timecard (role staff)" in started
    assert "This use case decides what you do" in started and started.endswith("Enter 8 hours.\nSave.")
    second = result_text(run(session.call("next_pass", {})))
    assert "pass 2 of 2" in second and "Use case UC-01: Create a timecard" in second
    assert "Enter 8 hours.\nSave." in second
    call_ok(session, "finish", {"summary": "done", "skipped_steps": [], "deleted_rows": []})
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    assert document["run"]["usecase"] == {"id": "UC-01", "title": "Create a timecard"}
    assert "| Use case | UC-01: Create a timecard |" in (tmp_path / "run" / "report.md").read_text("utf-8")


def test_outputs_without_use_case_have_no_use_case(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    started = run(session.start("--role staff --lang fr:fr_CA"))
    assert "Use case" not in started
    assert "Use case" not in result_text(run(session.call("next_pass", {})))
    call_ok(session, "finish", {"summary": "done", "skipped_steps": [], "deleted_rows": []})
    assert "usecase" not in json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["run"]
    assert "| Use case |" not in (tmp_path / "run" / "report.md").read_text("utf-8")

