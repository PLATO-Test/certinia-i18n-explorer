"""Use cases: reading and validation, the --usecase option, and the use case in the results and outputs."""

import json

import pytest

from certinia_i18n_explorer import usecases
from certinia_i18n_explorer.options import OptionsError, parse
from certinia_i18n_explorer.usecases import UseCase, UseCaseError
from test_passes import PsaOrg, make_session, run, text_of

VALID = """\
---
role: resource
---
# UC-01 Create a timecard for the current week from an assignment

Open Time Entry on the current week. Use Create from Assignments.
Enter 8 hours Monday to Friday. Save. Do not submit.
"""

USECASE = UseCase(id="UC-01", title="Create a timecard", role="resource", body="Enter 8 hours.\nSave.")


def write(tmp_path, name, text, encoding="utf-8"):
    folder = tmp_path / "usecases"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.md").write_bytes(text.encode(encoding))


# -- reading and validation -------------------------------------------------------
def test_a_valid_use_case(tmp_path):
    write(tmp_path, "UC-01", VALID)
    usecase = usecases.load("UC-01", tmp_path)
    assert (usecase.id, usecase.title, usecase.role) == \
        ("UC-01", "Create a timecard for the current week from an assignment", "resource")
    assert usecase.body == ("Open Time Entry on the current week. Use Create from Assignments.\n"
                            "Enter 8 hours Monday to Friday. Save. Do not submit.")


def test_a_file_written_on_windows_reads_the_same(tmp_path):
    write(tmp_path, "UC-01", VALID.replace("\n", "\r\n"), encoding="utf-8-sig")  # CRLF and a BOM
    assert usecases.load("UC-01", tmp_path) == usecases.parse(VALID, tmp_path / "usecases" / "UC-01.md")


def test_a_role_list_of_one_is_one_role(tmp_path):
    write(tmp_path, "UC-01", VALID.replace("role: resource", "role: [resource]"))
    assert usecases.load("UC-01", tmp_path).role == "resource"


def test_sections_and_markdown_stay_in_the_body(tmp_path):
    write(tmp_path, "UC-01", VALID + "\n## Then\n\n- Requires: a Vacation assignment\n")
    assert usecases.load("UC-01", tmp_path).body.endswith("## Then\n\n- Requires: a Vacation assignment")


@pytest.mark.parametrize("text, message", [
    (VALID.replace("role: resource", "role: [resource, approver]"),
     r"several roles \(resource, approver\) is not supported yet \(it needs act_as\)"),
    (VALID.replace("role: resource", "role: []"), "role: the list is empty"),
    (VALID.replace("role: resource", "role:"), "role: expected a role name"),
    (VALID.replace("role: resource", "role: [resource, 3]"), "role: expected a role name"),
    (VALID.replace("role: resource", "role: resource\nstart: /lightning/page/home"),
     "unknown start in the front matter; the only field is role"),
    (VALID.replace("role: resource", "title: x"), "unknown title"),
    (VALID.replace("role: resource\n", "# nothing\n"), "missing role"),
    (VALID.replace("role: resource", "- resource"), "the front matter must be 'role: <role>'"),
    (VALID.replace("role: resource", "role: [unclosed"), "cannot read the front matter"),
    (VALID.split("---\n", 2)[2], "expected a front matter first"),
    (VALID.replace("# UC-01 Create", "# UC-02 Create"), "the heading's id 'UC-02' must equal the file name 'UC-01'"),
    (VALID.replace("# UC-01 Create", "UC-01 Create"), "expected a heading '# <ID> <title>'"),
    (VALID.replace("# UC-01 Create a timecard for the current week from an assignment", "# UC-01"),
     "expected a heading '# <ID> <title>'"),
    (VALID.split("\n\nOpen")[0] + "\n", "the text after the heading is empty"),
])
def test_an_invalid_use_case_names_the_file_and_what_is_wrong(tmp_path, text, message):
    write(tmp_path, "UC-01", text)
    with pytest.raises(UseCaseError, match=message) as error:
        usecases.load("UC-01", tmp_path)
    assert "UC-01.md" in str(error.value)


def test_a_missing_use_case_lists_the_use_cases_there_are(tmp_path):
    write(tmp_path, "UC-01", VALID)
    with pytest.raises(UseCaseError, match="there is no use case UC-09 .*; use cases: UC-01"):
        usecases.load("UC-09", tmp_path)
    with pytest.raises(UseCaseError, match="use cases: none"):
        usecases.load("UC-01", tmp_path / "elsewhere")


@pytest.mark.parametrize("usecase_id", ["../config/run", "UC-01/../x", "", ".hidden", "a b"])
def test_a_use_case_id_is_never_a_path(tmp_path, usecase_id):
    with pytest.raises(UseCaseError, match="is not a use case id"):
        usecases.load(usecase_id, tmp_path)


def test_the_check_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    assert usecases.main(["check"]) == 1 and "no use cases" in capsys.readouterr().err
    write(tmp_path, "UC-01", VALID)
    assert usecases.main(["check"]) == 0
    assert "ok     UC-01: Create a timecard for the current week from an assignment (role resource)" in \
        capsys.readouterr().out
    write(tmp_path, "UC-02", VALID)
    assert usecases.main(["check"]) == 1
    assert "error  " in capsys.readouterr().out
    assert usecases.main([]) == 2


# -- the --usecase option -----------------------------------------------------------
def loader(usecase_id):
    if usecase_id != "UC-01":
        raise UseCaseError(f"there is no use case {usecase_id}")
    return USECASE


def test_the_use_case_sets_the_role():
    opts = parse("--usecase UC-01 --lang fr:fr_CA --max-tool-calls 120", loader)
    assert (opts.usecase, opts.role, opts.lang) == (USECASE, "resource", "fr:fr_CA")
    assert opts.limits.max_tool_calls == 120
    assert opts.base_url == ""  # the server builds it from the run config


def test_a_role_equal_to_the_use_case_is_accepted():
    assert parse("--usecase UC-01 --role resource", loader).role == "resource"


@pytest.mark.parametrize("arguments, message", [
    ("--usecase UC-01 --role approver", "--role approver conflicts with use case UC-01, which sets resource"),
    ("--usecase UC-01 https://site.example", "leave out the URL https://site.example"),
    ("--usecase UC-09", "--usecase: there is no use case UC-09"),
    ("--usecase", "--usecase needs a value"),
    ("--usecase UC-01 --usecase UC-01", "--usecase is given more than once"),
    ("--usecase UC-01 --start /lightning/page/home", "unknown option --start"),
    ("--charter UC-01", "unknown option --charter"),
    ("https://site.example --lang fr:fr_CA", "--lang needs --role or --usecase"),
])
def test_invalid_usecase_options(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments, loader)


def test_a_run_without_use_case_keeps_role():
    opts = parse("--role resource")
    assert (opts.usecase, opts.role) == (None, "resource")
    assert parse("https://site.example").usecase is None


# -- the use case in the results and the outputs ----------------------------------
def test_the_agent_gets_the_use_case_at_start_and_at_next_pass(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    session.info.usecase = USECASE
    started = run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    assert "Use case UC-01: Create a timecard (role resource)" in started
    assert "This use case decides what you do" in started and started.endswith("Enter 8 hours.\nSave.")
    second = text_of(run(session.call("next_pass", {})))
    assert "pass 2 of 2" in second and "Use case UC-01: Create a timecard" in second
    assert "Enter 8 hours.\nSave." in second
    run(session.call("finish", {"summary": "done"}))
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    assert document["run"]["usecase"] == {"id": "UC-01", "title": "Create a timecard"}
    assert "| Use case | UC-01: Create a timecard |" in (tmp_path / "run" / "report.md").read_text("utf-8")


def test_outputs_without_use_case_have_no_use_case(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    started = run(session.start("--role resource --lang fr:fr_CA"))
    assert "Use case" not in started
    assert "Use case" not in text_of(run(session.call("next_pass", {})))
    run(session.call("finish", {"summary": "done"}))
    assert "usecase" not in json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["run"]
    assert "| Use case |" not in (tmp_path / "run" / "report.md").read_text("utf-8")

