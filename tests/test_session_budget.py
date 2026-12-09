"""The budget's wind-down through Session.call: what the agent is told and what is refused once a limit is
reached, the grace for findings, the calls after finish, and the run's status in findings.json."""

import json

import pytest

from certinia_i18n_explorer import session as session_module
from certinia_i18n_explorer.budget import Budget, Limits
from certinia_i18n_explorer.sf_lang import Pair
from sfdoubles import PsaOrg, make_session, result_text, run

FINDING = {"category": "missing_translation", "severity": "low", "locale": "target",
           "target_url": "https://example.lightning.force.com/lightning/page/home", "en_url": None, "element": None,
           "target_text": "Save", "en_text": None, "suggested_fix": None, "description": "d"}


def events_of(session):
    return [json.loads(line) for line in session.trajectory_file.read_text("utf-8").splitlines()]


def document_of(session):
    return json.loads((session.run_dir / "findings.json").read_text("utf-8"))


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def grace(monkeypatch):
    monkeypatch.setattr(session_module, "GRACE_REPORTS", 2)
    return 2


def test_every_result_carries_the_budget_line_and_wrap_up_starts_at_90_percent(tmp_path):
    session = make_session(tmp_path, PsaOrg(), limits=Limits(max_tool_calls=10))
    run(session.start("--role staff --lang fr:fr_CA"))
    texts = [result_text(run(session.call("read_page", {}))) for _ in range(9)]
    assert all("[budget] tool calls" in t for t in texts)
    assert "[budget] tool calls 8/10" in texts[7] and "WRAP UP" not in texts[7]
    assert "[budget] WRAP UP: tool calls is at 90%" in texts[8] and "EXHAUSTED" not in texts[8]


def test_the_call_that_reaches_the_limit_says_so_and_the_next_tool_is_refused(tmp_path):
    org = PsaOrg()
    session = make_session(tmp_path, org, limits=Limits(max_tool_calls=2))
    run(session.start("--role staff --lang fr:fr_CA"))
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
    run(session.start("--role staff --lang fr:fr_CA"))
    run(session.call("read_page", {}))
    replies = [result_text(run(session.call("report_finding", dict(FINDING, target_text=f"t{i}"))))
               for i in range(grace + 1)]
    assert all(f"recorded (finding {i + 1})" in r for i, r in enumerate(replies[:grace]))
    assert replies[grace].startswith("refused: no more findings can be recorded after the budget limit. Call finish.")
    assert len(session.store.findings) == grace

    finished = result_text(run(session.call("finish", {"summary": "out of budget"})))
    assert "run finished · status budget_exhausted · 2 findings" in finished
    assert "[budget]" not in finished  # finish gets no budget line
    document = document_of(session)
    assert document["run"]["status"] == "budget_exhausted"
    assert document["run"]["budget_used"]["exhausted"] == "tool_calls"
    assert [f["target_text"] for f in document["findings"]] == ["t0", "t1"]
    tools = [(e["tool"], e.get("after_limit"), e.get("refused_after_limit")) for e in events_of(session)[2:]]
    assert tools == [("report_finding", True, None), ("report_finding", True, None),
                     ("report_finding", None, True), ("finish", True, None)]


def test_every_call_after_finish_is_refused(tmp_path):
    org = PsaOrg(language="de", locale="de_DE")
    session = make_session(tmp_path, org)
    run(session.start("--role staff --lang fr:fr_CA"))
    run(session.call("finish", {"summary": "done"}))
    assert document_of(session)["run"]["status"] == "completed"
    for tool, args in (("read_page", {}), ("next_pass", {}), ("report_finding", FINDING), ("finish", {"summary": "x"})):
        text = result_text(run(session.call(tool, args)))
        assert text.startswith("run finished"), (tool, text)
    assert org.pair == Pair("de", "de_DE") and session.store.findings == []
    assert [e.get("after_stop") for e in events_of(session)[2:]] == [True] * 4
    assert document_of(session)["run"]["finish_summary"] == "done"  # the second finish changed nothing


def test_time_runs_out_between_calls(tmp_path):
    clock = Clock()
    session = make_session(tmp_path, PsaOrg(), limits=Limits(max_minutes=10))
    run(session.start("--role staff --lang fr:fr_CA"))
    session.budget = Budget(session.limits, clock=clock)
    clock.now = 9 * 60
    assert "WRAP UP: time is at 90%" in result_text(run(session.call("read_page", {})))
    clock.now = 10 * 60  # the agent thought for a minute: the next call comes after the limit
    refused = result_text(run(session.call("read_page", {})))
    assert "page text" not in refused and "EXHAUSTED: time reached" in refused
    run(session.call("finish", {"summary": "s"}))
    assert document_of(session)["run"]["status"] == "budget_exhausted"


def test_screenshots_count_against_their_own_limit(tmp_path):
    session = make_session(tmp_path, PsaOrg(), limits=Limits(max_screenshots=2))
    run(session.start("--role staff --lang fr:fr_CA"))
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
    run(session.start("--role staff --lang fr:fr_CA"))

    async def broken(cap):
        raise RuntimeError("the page went away")

    session.browser.read_page = broken
    result = run(session.call("read_page", {}))
    assert result.get("is_error") and result_text(result).startswith("error: the page went away")
    assert "[budget] tool calls 1/" in result_text(result)
    assert events_of(session)[-1]["is_error"] is True
    again = run(session.call("report_finding", FINDING))
    assert not again.get("is_error") and "recorded (finding 1)" in result_text(again)
