"""The budget's wind-down through Session.call: what the agent is told and what is refused once a limit is
reached, the grace for findings, the calls after finish, and the run's status in findings.json."""


import pytest

from certinia_i18n_explorer import session as session_module
from certinia_i18n_explorer.budget import Budget, Limits
from certinia_i18n_explorer.sf_lang import Pair
from certinia_i18n_explorer.usecases import UseCase
from helpers import Clock, run_outputs
from sfdoubles import PsaOrg, finding, make_session, result_text, run

FINDING = finding()


def events_of(session):
    return run_outputs(session.run_dir).events


def document_of(session):
    return run_outputs(session.run_dir).document


@pytest.fixture
def grace(monkeypatch):
    monkeypatch.setattr(session_module, "GRACE_REPORTS", 2)
    return 2


def test_every_result_carries_the_budget_line_and_wrap_up_starts_at_90_percent(tmp_path):
    session = make_session(tmp_path, PsaOrg(), limits=Limits(max_tool_calls=10))
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    texts = [result_text(run(session.call("read_page", {}))) for _ in range(9)]
    assert all("[budget] tool calls" in t for t in texts)
    assert "[budget] tool calls 8/10" in texts[7] and "WRAP UP" not in texts[7]
    assert "[budget] WRAP UP: tool calls is at 90%" in texts[8] and "EXHAUSTED" not in texts[8]


def test_the_call_that_reaches_the_limit_says_so_and_the_next_tool_is_refused(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org, limits=Limits(max_tool_calls=2))
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    run(session.call("read_page", {}))
    last = result_text(run(session.call("checkpoint", {"name": "home"})))
    assert "checkpoint home saved" in last  # the call that reaches the limit still runs
    assert "[budget] EXHAUSTED: tool calls reached. Only report_finding and finish are accepted now." in last

    refused = run(session.call("next_pass", {}))
    assert result_text(refused).startswith("[budget] tool calls 3/2") and not refused.get("is_error")
    assert org.pair == Pair("en_US", "en_CA") and len(session.passes.records) == 1  # next_pass did not run
    run(session.call("checkpoint", {"name": "other"}))
    assert not (session.run_dir / "checkpoints" / "p1-other.txt").exists()
    flags = [(e["tool"], e.get("refused_after_limit"), e.get("after_limit")) for e in events_of(session)[1:]]
    assert flags == [("read_page", None, None), ("checkpoint", None, None),
                     ("next_pass", True, None), ("checkpoint", True, None)]


def test_findings_are_accepted_for_a_grace_then_refused_and_finish_ends_the_run_as_budget_exhausted(
        tmp_path, grace):
    session = make_session(tmp_path, PsaOrg(), limits=Limits(max_tool_calls=1))
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    run(session.call("read_page", {}))
    replies = [result_text(run(session.call("report_finding", dict(FINDING, target_text=f"t{i}"))))
               for i in range(grace + 1)]
    assert all(f"recorded (finding {i + 1})" in r for i, r in enumerate(replies[:grace]))
    assert replies[grace].startswith("refused: no more findings can be recorded after the budget limit. Call finish.")
    assert len(session.store.findings) == grace

    finished = result_text(run(session.call("finish", {"summary": "out of budget", "skipped_steps": [], "deleted_rows": []})))
    assert "run finished · status budget_exhausted · 2 findings" in finished
    assert "[budget]" not in finished  # finish gets no budget line
    document = document_of(session)
    assert document["run"]["status"] == "budget_exhausted"
    assert document["run"]["budget_used"]["exhausted"] == "tool_calls"
    assert [f["target_text"] for f in document["findings"]] == ["t0", "t1"]
    tools = [(e["tool"], e.get("after_limit"), e.get("refused_after_limit")) for e in events_of(session)[2:]]
    assert tools == [("report_finding", True, None), ("report_finding", True, None),
                     ("report_finding", None, True), ("finish", True, None)]


@pytest.mark.parametrize("exhausted", [False, True])
@pytest.mark.parametrize("given, wrong", [
    ({}, "skipped_steps not recorded: missing"),
    ({"skipped_steps": [{"passes": [1], "step": "Log out"}]}, "skipped_steps not recorded: $[0]: required ['passes', 'step', 'reason']"),
    ({"skipped_steps": [{"passes": [], "step": "Log out", "reason": "x"}]}, "skipped_steps not recorded: $[0].passes"),
    ({"skipped_steps": "none"}, "skipped_steps not recorded: $: type array"),
])
def test_a_finish_without_a_valid_list_still_ends_the_run_and_keeps_the_other_list(tmp_path, exhausted, given, wrong):
    """The agent stops after finish: a refused one would leave the browser open and the outputs incomplete."""
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org, limits=Limits(max_tool_calls=1 if exhausted else 10))
    session.info.usecase = UseCase(id="UC-01", title="Title", role="staff", body="Log out.")
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    run(session.call("read_page", {}))
    deleted = [{"passes": [1], "row": "Analysis", "saved": True}]
    result = run(session.call("finish", {"summary": "s", "deleted_rows": deleted, **given}))
    assert not result.get("is_error") and wrong in result_text(result)
    assert session.finished and session.closed and org.pair == Pair("de", "de_DE")
    document = document_of(session)["run"]
    assert document["status"] == ("budget_exhausted" if exhausted else "completed")
    assert "skipped_steps" not in document and document["deleted_rows"] == deleted
    assert "**Use case steps not done:** not reported by the agent." in run_outputs(session.run_dir).report


def test_a_malformed_list_of_deleted_rows_is_named_and_the_skipped_steps_are_kept(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    skipped = [{"passes": [1], "step": "Log out", "reason": "refused"}]
    result = result_text(run(session.call("finish", {"summary": "s", "skipped_steps": skipped, "deleted_rows": "none"})))
    assert "deleted_rows not recorded: $: type array" in result and "skipped_steps not recorded" not in result
    document = document_of(session)["run"]
    assert document["skipped_steps"] == skipped and "deleted_rows" not in document


def test_every_call_after_finish_is_refused(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    run(session.call("finish", {"summary": "done", "skipped_steps": [], "deleted_rows": []}))
    assert document_of(session)["run"]["status"] == "completed"
    for tool, args in (("read_page", {}), ("next_pass", {}), ("report_finding", FINDING),
                       ("finish", {"summary": "x", "skipped_steps": [], "deleted_rows": []})):
        text = result_text(run(session.call(tool, args)))
        assert text.startswith("run finished"), (tool, text)
    assert org.pair == Pair("de", "de_DE") and session.store.findings == []
    assert [e.get("after_stop") for e in events_of(session)[2:]] == [True] * 4
    assert document_of(session)["run"]["finish_summary"] == "done"  # the second finish changed nothing


def test_time_runs_out_between_calls(tmp_path):
    clock = Clock()
    session = make_session(tmp_path, PsaOrg(), limits=Limits(max_minutes=10))
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    session.budget = Budget(session.limits, clock=clock)
    clock.now = 9 * 60
    assert "WRAP UP: time is at 90%" in result_text(run(session.call("read_page", {})))
    clock.now = 10 * 60  # the agent thought for a minute: the next call comes after the limit
    refused = result_text(run(session.call("read_page", {})))
    assert "page text" not in refused and "EXHAUSTED: time reached" in refused
    run(session.call("finish", {"summary": "s", "skipped_steps": [], "deleted_rows": []}))
    assert document_of(session)["run"]["status"] == "budget_exhausted"


FINISH = {"summary": "s", "skipped_steps": [], "deleted_rows": []}


def started(tmp_path, **limits):
    clock = Clock()
    session = make_session(tmp_path, PsaOrg(), limits=Limits(**limits))
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    session.budget = Budget(session.limits, clock=clock)
    return session, clock


def test_the_first_wrap_up_is_recorded_and_the_run_stays_completed(tmp_path):
    session, clock = started(tmp_path, max_tool_calls=10, max_minutes=10)
    run(session.call("read_page", {}))
    assert session.document()["run"]["budget_used"]["wrap_up"] is None
    clock.now = 9.2 * 60
    assert "WRAP UP: time is at 90%" in result_text(run(session.call("read_page", {})))
    session.budget.tool_calls = 8
    assert "WRAP UP: tool calls is at 90%" in result_text(run(session.call("read_page", {})))
    run(session.call("finish", FINISH))
    document = document_of(session)["run"]
    assert document["status"] == "completed"
    assert document["budget_used"]["wrap_up"] == {"limit": "time", "tool_call": 2, "minutes": 9.2}
    assert "told to wrap up near the time limit" in run_outputs(session.run_dir).report


def test_a_wrap_up_stays_in_the_data_of_an_exhausted_run(tmp_path):
    session, clock = started(tmp_path, max_minutes=10)
    clock.now = 9 * 60
    run(session.call("read_page", {}))
    clock.now = 10 * 60
    run(session.call("finish", FINISH))
    document = document_of(session)["run"]
    assert document["status"] == "budget_exhausted" and document["budget_used"]["exhausted"] == "time"
    assert document["budget_used"]["wrap_up"] == {"limit": "time", "tool_call": 1, "minutes": 9.0}


@pytest.mark.parametrize("used_before", [8, 9])  # finish is the call that reaches 90%, or the last one allowed
def test_finish_itself_uses_up_no_limit(tmp_path, used_before):
    session, clock = started(tmp_path, max_tool_calls=10)
    session.budget.tool_calls = used_before
    run(session.call("finish", FINISH))
    assert "WRAP UP" not in result_text(run(session.call("read_page", {})))  # nor does a call after it
    session.write_outputs()
    document = document_of(session)["run"]
    assert document["status"] == "completed"
    assert (document["budget_used"]["exhausted"], document["budget_used"]["wrap_up"]) == (None, None)


def test_the_time_after_finish_does_not_count(tmp_path):
    session, clock = started(tmp_path, max_minutes=10)
    restore = session._restore_language

    async def slow_restore():
        clock.now = 11 * 60
        return await restore()

    session._restore_language = slow_restore
    clock.now = 8 * 60
    run(session.call("finish", FINISH))
    document = document_of(session)["run"]
    assert document["status"] == "completed" and clock.now == 11 * 60
    assert document["budget_used"]["minutes"] == 8.0 and document["budget_used"]["exhausted"] is None
    assert "limit reached" not in run_outputs(session.run_dir).report


def test_screenshots_count_against_their_own_limit(tmp_path):
    session = make_session(tmp_path, PsaOrg(), limits=Limits(max_screenshots=2))
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))
    first = run(session.call("screenshot", {}))
    assert [b["type"] for b in first["content"]] == ["image", "text"]
    assert "screenshot 1/2 saved" in result_text(first)
    assert "EXHAUSTED: screenshots reached" in result_text(run(session.call("screenshot", {"full_page": True})))
    assert (session.run_dir / "screenshots" / "002.png").is_file()
    refused = run(session.call("screenshot", {}))
    assert [b["type"] for b in refused["content"]] == ["text"] and not (session.run_dir / "screenshots" / "003.png").exists()
    shots = [e for e in events_of(session) if e["tool"] == "screenshot"]
    assert [(e.get("screenshot"), e.get("full_page")) for e in shots] == [
        ("screenshots/001.png", False), ("screenshots/002.png", True), (None, None)]


def test_a_tool_that_raises_is_an_error_result_and_the_run_goes_on(tmp_path):
    session = make_session(tmp_path, PsaOrg())
    run(session.start("--usecase UC-01 --lang fr:fr_CA"))

    async def broken(cap):
        raise RuntimeError("the page went away")

    session.browser.read_page = broken
    result = run(session.call("read_page", {}))
    assert result.get("is_error") and result_text(result).startswith("error: the page went away")
    assert "[budget] tool calls 1/" in result_text(result)
    assert events_of(session)[-1]["is_error"] is True
    again = run(session.call("report_finding", FINDING))
    assert not again.get("is_error") and "recorded (finding 1)" in result_text(again)
