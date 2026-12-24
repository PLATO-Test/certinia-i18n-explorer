"""record_agent: what the explorer ran on, read from the hook input and its transcript."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from certinia_i18n_explorer.browser import BrowserSession, Org
from certinia_i18n_explorer.budget import Limits
from certinia_i18n_explorer.findings import load_schema
from certinia_i18n_explorer.observe import long_path, observe, usage
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.session import RunInfo, Session

RUN_ID = "20261005-120000-localhost-5002"
NOW = datetime(2026, 10, 5, 12, 3, tzinfo=timezone.utc)


def entry(message_id, model="claude-sonnet-5-5", effort="high", **extra):
    return json.dumps({"type": "assistant", "effort": effort, "perTurnEffort": effort, **extra,
                       "message": {"id": message_id, "model": model, "content": []}})


TRANSCRIPT = [
    json.dumps({"type": "user", "message": {"content": f"run started · output folder runs/{RUN_ID}"}}),
    entry("msg_1"), entry("msg_1"),  # one response, two content blocks
    entry("msg_2"),
    entry("msg_3", model="claude-sonnet-5", effort="medium"),
    entry("msg_4", model="<synthetic>", effort="high"),
]


def write(tmp_path: Path, lines: list[str]) -> str:
    path = tmp_path / "agent-a1.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def hook_input(path: str, **changes) -> dict:
    return {"agent_type": "certinia-i18n-explorer:explorer", "agent_transcript_path": path, "effort_level": "high", **changes}


def test_responses_are_counted_per_model_and_effort_level():
    models, efforts = usage(TRANSCRIPT)
    assert models == {"claude-sonnet-5-5": 2, "claude-sonnet-5": 1}
    assert efforts == {"high": 3, "medium": 1}


def test_unexpected_entries_are_skipped():
    lines = ["not json", "[]", json.dumps({"type": "assistant"}), json.dumps({"type": "assistant", "message": "x"}),
             json.dumps({"type": "assistant", "message": {"id": 3}}),
             json.dumps({"type": "assistant", "message": {"id": "m", "model": None}, "effort": 5})]
    assert usage(lines) == (None, None)
    no_per_turn = json.dumps({"type": "assistant", "effort": "low", "message": {"id": "m", "model": "x"}})
    assert usage([no_per_turn]) == ({"x": 1}, {"low": 1})


def test_observed_block(tmp_path):
    observed = observe(hook_input(write(tmp_path, TRANSCRIPT)), RUN_ID, NOW)
    assert observed == {"source": "subagent_stop_hook", "recorded_at": "2026-10-05T12:03:00+00:00",
                        "agent_type": "certinia-i18n-explorer:explorer",
                        "models": {"claude-sonnet-5-5": 2, "claude-sonnet-5": 1},
                        "effort_levels": {"high": 3, "medium": 1}, "effort_at_stop": "high"}


def test_a_transcript_of_another_run_is_ignored(tmp_path):
    assert observe(hook_input(write(tmp_path, TRANSCRIPT)), "20261005-130000-localhost-5002", NOW) is None


def test_an_unreadable_transcript_leaves_only_the_hook_values(tmp_path):
    for path in (str(tmp_path / "missing.jsonl"), "", None, 42):
        observed = observe(hook_input(path), RUN_ID, NOW)
        assert observed["models"] is None and observed["effort_levels"] is None
        assert observed["agent_type"] == "certinia-i18n-explorer:explorer" and observed["effort_at_stop"] == "high"


def test_unexpected_hook_values_become_null(tmp_path):
    observed = observe(hook_input(write(tmp_path, TRANSCRIPT), agent_type="", effort_level="${effort.level}"),
                       RUN_ID, NOW)
    assert observed["agent_type"] is None and observed["effort_at_stop"] is None
    assert observe({}, RUN_ID, NOW)["effort_at_stop"] is None


def test_long_windows_paths_are_addressed_with_the_extended_prefix():
    assert str(long_path("C:\\Users\\a\\agent.jsonl", windows=True)) == "\\\\?\\C:\\Users\\a\\agent.jsonl"
    assert str(long_path("C:/Users/a/agent.jsonl", windows=True)) == "\\\\?\\C:\\Users\\a\\agent.jsonl"
    assert long_path("/home/a/agent.jsonl", windows=False) == Path("/home/a/agent.jsonl")


def test_record_agent_rewrites_the_run_outputs(tmp_path):
    explorer = Explorer()
    base_url = "https://example.my.salesforce.com/lightning/page/home"
    info = RunInfo(run_id=RUN_ID, base_url=base_url, plugin_version="0.3.0", preset="sonnet-high",
                   model_configured="claude-sonnet-5-5", effort_configured="high",
                   run_dir=tmp_path / RUN_ID, display_dir=f"runs/{RUN_ID}", role="staff")
    browser = BrowserSession(base_url=base_url, messages=explorer.texts,  # never started: no browser runs here
                             org=Org.from_instance_url("https://example.my.salesforce.com"))
    session = Session(info=info, texts=explorer.texts, limits=Limits(), browser=browser, schema=load_schema())
    session.write_outputs()
    run = json.loads((info.run_dir / "findings.json").read_text(encoding="utf-8"))["run"]
    assert (run["preset"], run["effort_configured"], run["observed"]) == ("sonnet-high", "high", None)

    explorer.session = session
    transcript = write(tmp_path, TRANSCRIPT)
    stopped = hook_input(transcript, agent_type="certinia-i18n-explorer:explorer-sonnet-high")
    result = asyncio.run(explorer.call("record_agent", stopped))
    assert not result.is_error
    assert result.content[0].text == f"recorded the agent's model and effort level in run {RUN_ID}"
    observed = json.loads((info.run_dir / "findings.json").read_text(encoding="utf-8"))["run"]["observed"]
    assert observed["agent_type"] == "certinia-i18n-explorer:explorer-sonnet-high"
    assert observed["models"] == {"claude-sonnet-5-5": 2, "claude-sonnet-5": 1}
    report = (info.run_dir / "report.md").read_text(encoding="utf-8")
    assert ("| Model | configured: claude-sonnet-5-5 · used: claude-sonnet-5-5 (2 responses), claude-sonnet-5 (1 response) |"
            in report)

    other_run = tmp_path / "agent-b2.jsonl"
    other_run.write_text(entry("msg_9") + "\n", encoding="utf-8")
    other = asyncio.run(explorer.call("record_agent", hook_input(str(other_run))))
    assert other.content[0].text == "nothing recorded: no run of this agent"
    assert json.loads((info.run_dir / "findings.json").read_text(encoding="utf-8"))["run"]["observed"] == observed


def test_record_agent_without_a_run():
    result = asyncio.run(Explorer().call("record_agent", {}))
    assert not result.is_error and result.content[0].text == "nothing recorded: no run of this agent"
