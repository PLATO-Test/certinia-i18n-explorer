"""Charters: loading and validation, the --charter option, and the charter in the results and outputs."""

import json

import pytest

from certinia_i18n_explorer import charters
from certinia_i18n_explorer.charters import Charter, CharterError
from certinia_i18n_explorer.options import DEFAULT_START, OptionsError, parse
from test_passes import PsaOrg, make_session, run, text_of

VALID = """\
id: TS-01
title: Enter hours on a global project
role: resource
start: /lightning/page/home
goal: |
  Create a timecard and Save it.
focus:
  - validation messages
  - number formats
out_of_scope: Submit, Recall.
"""

CHARTER = Charter(id="TS-01", title="Enter hours", role="resource", start="/lightning/page/home",
                  goal="Save a timecard.", focus="- validation messages", out_of_scope="Submit.")


def write(tmp_path, name, text):
    folder = tmp_path / "charters"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.yaml").write_text(text, encoding="utf-8")


# -- loading and validation -----------------------------------------------------
def test_a_valid_charter(tmp_path):
    write(tmp_path, "TS-01", VALID)
    charter = charters.load("TS-01", tmp_path)
    assert (charter.id, charter.role, charter.start) == ("TS-01", "resource", "/lightning/page/home")
    assert charter.goal == "Create a timecard and Save it."
    assert charter.focus == "- validation messages\n- number formats"  # a list becomes `- item` lines
    assert charter.out_of_scope == "Submit, Recall."


@pytest.mark.parametrize("text, message", [
    (VALID.replace("role: resource\n", ""), "missing role"),
    (VALID + "checkpoints: [saved]\n", "unknown checkpoints"),
    (VALID.replace("id: TS-01", "id: TS-02"), "id 'TS-02' must equal the file name 'TS-01'"),
    (VALID.replace("start: /lightning/page/home", "start: lightning/page/home"), "start: expected a path starting with '/'"),
    (VALID.replace("title: Enter hours on a global project", "title: ''"), "title: expected one line of text"),
    (VALID.replace("title: Enter hours on a global project", "title: [a, b]"), "title: expected one line of text"),
    (VALID.replace("out_of_scope: Submit, Recall.", "out_of_scope: []"), "out_of_scope: expected a non-empty text"),
    (VALID.replace("out_of_scope: Submit, Recall.", "out_of_scope: [Submit, '']"), "out_of_scope: item 2: expected a non-empty"),
    (VALID.replace("out_of_scope: Submit, Recall.", "out_of_scope:\n  - Names: data"),"item 1 is read as a mapping .*; quote"),
    (VALID.replace("out_of_scope: Submit, Recall.", "out_of_scope: 3"), "out_of_scope: expected a non-empty text"),
    ("- a list\n", "expected a mapping of the fields id, title, role, start, goal, focus, out_of_scope"),
    ("", "expected a mapping"),
    ("id: [unclosed\n", "cannot read"),
])
def test_an_invalid_charter_names_the_file_and_the_field(tmp_path, text, message):
    write(tmp_path, "TS-01", text)
    with pytest.raises(CharterError, match=message) as error:
        charters.load("TS-01", tmp_path)
    assert "TS-01.yaml" in str(error.value)


def test_a_missing_charter_lists_the_charters_there_are(tmp_path):
    write(tmp_path, "TS-01", VALID)
    with pytest.raises(CharterError, match="there is no charter TS-09 .*; charters: TS-01"):
        charters.load("TS-09", tmp_path)
    with pytest.raises(CharterError, match="charters: none"):
        charters.load("TS-01", tmp_path / "elsewhere")


@pytest.mark.parametrize("charter_id", ["../config/run", "TS-01/../x", "", ".hidden", "a b"])
def test_a_charter_id_is_never_a_path(tmp_path, charter_id):
    with pytest.raises(CharterError, match="is not a charter id"):
        charters.load(charter_id, tmp_path)


def test_the_check_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    assert charters.main(["check"]) == 1 and "no charters" in capsys.readouterr().err
    write(tmp_path, "TS-01", VALID)
    assert charters.main(["check"]) == 0
    assert "ok     TS-01: Enter hours on a global project (role resource" in capsys.readouterr().out
    write(tmp_path, "TS-02", VALID)
    assert charters.main(["check"]) == 1
    assert "error  " in capsys.readouterr().out
    assert charters.main([]) == 2


# -- the --charter option ---------------------------------------------------------
def loader(charter_id):
    if charter_id != "TS-01":
        raise CharterError(f"there is no charter {charter_id}")
    return CHARTER


def test_the_charter_sets_role_and_start():
    opts = parse("--charter TS-01 --lang fr:fr_CA --max-tool-calls 120", loader)
    assert (opts.charter, opts.role, opts.start_path, opts.lang) == (CHARTER, "resource", CHARTER.start, "fr:fr_CA")
    assert opts.limits.max_tool_calls == 120
    assert opts.base_url == ""  # the server builds it from the run config


def test_role_and_start_equal_to_the_charter_are_accepted():
    opts = parse("--charter TS-01 --role resource --start /lightning/page/home", loader)
    assert (opts.role, opts.start_path) == ("resource", "/lightning/page/home")


@pytest.mark.parametrize("arguments, message", [
    ("--charter TS-01 --role approver", "--role approver conflicts with charter TS-01, which sets resource"),
    ("--charter TS-01 --start /lightning/o/Account/home", "--start /lightning/o/Account/home conflicts with charter TS-01"),
    ("--charter TS-01 https://site.example", "leave out the URL https://site.example"),
    ("--charter TS-09", "--charter: there is no charter TS-09"),
    ("--charter", "--charter needs a value"),
    ("--charter TS-01 --charter TS-01", "--charter is given more than once"),
    ("https://site.example --start /x", "--start needs --role or --charter"),
])
def test_invalid_charter_options(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments, loader)


def test_a_run_without_charter_stays_as_it_was():
    opts = parse("--role resource")
    assert (opts.charter, opts.start_path) == (None, DEFAULT_START)
    assert parse("https://site.example").charter is None


# -- the charter in the results and the outputs --------------------------------
def test_the_agent_gets_the_charter_at_start_and_at_next_pass(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    session.info.charter = CHARTER
    started = run(session.start("--charter TS-01 --lang fr:fr_CA"))
    assert "Charter TS-01: Enter hours" in started and "Goal:\nSave a timecard." in started
    assert "Out of scope (do not do or open):\nSubmit." in started and "start page /lightning/page/home" in started
    second = text_of(run(session.call("next_pass", {})))
    assert "pass 2 of 2" in second and "Charter TS-01: Enter hours" in second
    run(session.call("finish", {"summary": "done"}))
    document = json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))
    assert document["run"]["charter"] == {"id": "TS-01", "title": "Enter hours"}
    assert "| Charter | TS-01: Enter hours |" in (tmp_path / "run" / "report.md").read_text("utf-8")


def test_outputs_without_charter_have_no_charter(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    started = run(session.start("--role resource --lang fr:fr_CA"))
    assert "Charter" not in started
    assert "Charter" not in text_of(run(session.call("next_pass", {})))
    run(session.call("finish", {"summary": "done"}))
    assert "charter" not in json.loads((tmp_path / "run" / "findings.json").read_text("utf-8"))["run"]
    assert "| Charter |" not in (tmp_path / "run" / "report.md").read_text("utf-8")
