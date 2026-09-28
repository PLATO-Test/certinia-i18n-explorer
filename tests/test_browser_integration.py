"""The browser tools against a live bilingual site (http://localhost:5001 by default).

Skipped when the site is not reachable. Set I18N_EXPLORER_TEST_URL to use another site.
Only generic behaviour is checked; nothing here depends on the site's content.
"""

import asyncio
import json
import os
import re
import urllib.request

import pytest

from i18n_explorer.server import Explorer

BASE_URL = os.environ.get("I18N_EXPLORER_TEST_URL", "http://localhost:5001")


def _reachable(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3):
            return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _reachable(BASE_URL), reason=f"{BASE_URL} is not reachable; start the site to run these tests")


def text_of(result) -> str:
    return "\n".join(block.text for block in result.content if block.type == "text")


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    return tmp_path


def test_a_full_run_writes_every_output(project):
    async def scenario():
        explorer = Explorer()
        results = {}
        results["no_run"] = await explorer.call("read_page", {})
        results["start"] = await explorer.call("start_run", {"arguments": f"{BASE_URL} --max-tool-calls 30"})
        # the page the base URL landed on, after any redirect
        landed = re.search(r"navigated: (\S+)", text_of(results["start"])).group(1)
        results["info"] = await explorer.call("page_info", {})
        results["read"] = await explorer.call("read_page", {})
        results["refused"] = await explorer.call("navigate", {"url": "https://example.com/"})
        results["shot"] = await explorer.call("screenshot", {})
        results["missing"] = await explorer.call("click", {"target": {"testid": "no-such-element-anywhere"}})
        results["invalid"] = await explorer.call("report_finding", {"category": "other"})
        results["finding"] = await explorer.call("report_finding", {
            "category": "other", "severity": "low", "locale": "fr", "fr_url": landed,
            "en_url": None, "element": None, "fr_text": "test", "en_text": None, "suggested_fix": None,
            "description": "Integration test finding."})
        results["finish"] = await explorer.call("finish", {"summary": "integration test"})
        results["after"] = await explorer.call("read_page", {})
        await explorer.close()
        return results

    r = run(scenario())
    assert r["no_run"].is_error and "Call start_run first" in text_of(r["no_run"])
    assert not r["start"].is_error, text_of(r["start"])
    assert "Budget: 30 tool calls, 20 screenshots, 25 minutes." in text_of(r["start"])
    assert "status 200" in text_of(r["start"])
    assert "html lang:" in text_of(r["info"])
    assert text_of(r["read"]).startswith("URL: " + BASE_URL)
    assert "[budget] tool calls 2/30" in text_of(r["read"])
    assert not r["refused"].is_error and "refused: https://example.com/ is not on" in text_of(r["refused"])
    assert any(block.type == "image" for block in r["shot"].content)
    assert r["missing"].is_error and "no match for testid=no-such-element-anywhere" in text_of(r["missing"])
    assert text_of(r["invalid"]).startswith("invalid: ")
    assert text_of(r["finding"]).startswith("recorded (finding 1)")
    assert "status completed · 1 findings (0 high, 0 medium, 1 low)" in text_of(r["finish"])
    assert text_of(r["after"]).startswith("run finished")

    (run_dir,) = (project / "i18n-explorer-runs").iterdir()
    assert f"report: i18n-explorer-runs/{run_dir.name}/report.md" in text_of(r["finish"])
    assert {p.name for p in run_dir.iterdir()} == {"report.md", "findings.json", "trajectory.jsonl", "screenshots"}
    assert [p.name for p in (run_dir / "screenshots").iterdir()] == ["004.png"]
    document = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))
    assert document["run"]["status"] == "completed"
    assert document["findings"][0]["evidence"][0] == "screenshots/004.png"
    events = [json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["seq"] for e in events] == list(range(0, 10))
    assert all("ts" in e and "result" in e for e in events)
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "## Coverage" in report and "### F001 · other · low" in report
    assert str(project) not in (run_dir / "trajectory.jsonl").read_text(encoding="utf-8")


def test_the_budget_winds_down_at_100_percent(project):
    async def scenario():
        explorer = Explorer()
        await explorer.call("start_run", {"arguments": f"{BASE_URL} --max-tool-calls 10"})
        results = [await explorer.call("page_info", {}) for _ in range(11)]
        report = await explorer.call("report_finding", {"category": "other"})
        finish = await explorer.call("finish", {"summary": "done"})
        await explorer.close()
        return results, report, finish

    results, report, finish = run(scenario())
    texts = [text_of(r) for r in results]
    assert "WRAP UP" not in texts[7]  # 8/10
    assert "WRAP UP: tool calls is at 90%" in texts[8]  # 9/10
    assert texts[9].startswith("html lang:")  # the call that reaches 100% still runs
    assert "EXHAUSTED: tool calls reached" in texts[9]
    assert texts[10].startswith("[budget] tool calls 11/10")  # refused: no result, only the budget
    assert "EXHAUSTED" in texts[10]
    assert text_of(report).startswith("invalid: ")  # report_finding is still accepted
    assert "status budget_exhausted" in text_of(finish)


def test_unreachable_base_url_is_a_clear_setup_error(project):
    async def scenario():
        explorer = Explorer()
        result = await explorer.call("start_run", {"arguments": "http://127.0.0.1:9 --max-tool-calls 3"})
        await explorer.close()
        return result

    result = run(scenario())
    assert result.is_error
    assert "cannot open http://127.0.0.1:9" in text_of(result)
    assert not (project / "i18n-explorer-runs").exists() or not any((project / "i18n-explorer-runs").iterdir())
