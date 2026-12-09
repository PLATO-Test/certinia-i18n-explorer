"""report.md from a findings document of a Salesforce run with two passes (tests/fixtures/findings.json) and the
coverage of its trajectory. The renderer is pure: no run is needed."""

import json
import re
from pathlib import Path

import pytest

from certinia_i18n_explorer import coverage
from certinia_i18n_explorer.options import PRESETS
from certinia_i18n_explorer.report_md import code, render

DOCUMENT = json.loads((Path(__file__).parent / "fixtures" / "findings.json").read_text(encoding="utf-8"))
HOME = "/lightning/page/home"
TIMECARD = "/lightning/r/pse__Timecard_Header__c/aHW000000000001/view"
EVENTS = [
    {"seq": 0, "tool": "start_run", "path": HOME, "lang": "en", "pass": 1},
    {"seq": 1, "tool": "click", "path": HOME, "lang": "en", "dialog_open": True, "dialogs": ["Submit Timecard"]},
    {"seq": 2, "tool": "click", "path": TIMECARD, "lang": "en", "blocked_navigations": ["https://elsewhere.example/x"]},
    {"seq": 3, "tool": "next_pass", "path": HOME, "lang": "fr", "pass": 2},
    {"seq": 4, "tool": "click", "path": HOME, "lang": "fr", "dialog_open": True, "dialogs": ["Submit Timecard"]},
    {"seq": 5, "tool": "press", "path_before": HOME, "lang_before": "fr", "path": HOME, "lang": "fr",
     "submit": {"form_index": 0, "form_testid": None, "fill": "filled"}},
    {"seq": 6, "tool": "navigate", "path": "/lightning/n/other", "lang": None},
    {"seq": 7, "tool": "report_finding"},
]


def report(document=DOCUMENT, events=EVENTS, target="fr") -> str:
    return render(document, coverage.build(events, target))


def with_run(**changes) -> dict:
    return {**DOCUMENT, "run": {**DOCUMENT["run"], **changes}}


def test_run_metadata():
    text = report()
    assert text.startswith("# i18n-explorer report: https://example.my.salesforce.com/lightning/page/home\n")
    for row in ("| Target | <https://example.my.salesforce.com/lightning/page/home> |",
                "| Use case | UC-01: Create a timecard for the current week from an assignment |",
                "| Site | <https://example.lightning.force.com> (opened from <https://example.my.salesforce.com>) |",
                "| Status | completed |",
                "| Duration | 21 min 30 s |", "| Preset | default |",
                "| Model | configured: claude-sonnet-5-5 · used: claude-sonnet-5-5 (21 responses) |",
                "| Effort | configured: high · used: high (21 responses) · at the agent's stop: high |",
                "| Agent | certinia-i18n-explorer:explorer |",
                "| Browser | Chromium 141.0.7390.37 (Playwright 1.56.0) · headless · 1920×1080 |",
                "| Plugin version | 0.12.0 |",
                "| Budget used | 97/120 tool calls · 6/20 screenshots · 21.5/25 min |",
                "| Started | 2026-12-09 10:00:00 -0500 |",
                "| Findings | 3 |"):
        assert row in text, row
    assert "**Agent's summary:** Followed UC-01 in English" in text
    assert "cost" not in text.lower()


def test_the_passes_the_cleanup_and_the_restore():
    text = report()
    assert ("| Pass 1 | `en_US:en_CA` · browser locale `en-US` · 3 checkpoints · 2 timecards deleted, 1 of them rejected "
            "first, 1 adjusted to Canceled, 1 Canceled left before it |") in text
    assert ("| Pass 2 | `fr:fr_CA` · browser locale `fr-CA` · 2 checkpoints · 1 timecard deleted, 1 Canceled left "
            "before it |") in text
    assert "| User's language | `de:de_DE` · restored |" in text
    assert text.index("| Pass 1 |") < text.index("| Pass 2 |") < text.index("| User's language |")


@pytest.mark.parametrize("restored, state", [(False, "NOT restored: set it back by hand"), (None, "not restored yet")])
def test_a_language_not_restored_says_so(restored, state):
    assert f"| User's language | `de:de_DE` · {state} |" in report(with_run(language_restored=restored))


def test_a_pass_without_a_browser_locale_or_cleanup():
    passes = [{"pass": 1, "pass_lang": "en_US:en_CA", "checkpoints": ["a"], "deleted_timecards": []}]
    text = report(with_run(passes=passes))
    assert "| Pass 1 | `en_US:en_CA` · 1 checkpoint · 0 timecards deleted before it |" in text


def test_a_run_without_passes_or_use_case_has_no_such_rows():
    run = {k: v for k, v in DOCUMENT["run"].items() if k not in ("passes", "usecase", "language_original",
                                                                 "language_restored", "target")}
    text = render({"run": run, "findings": []}, coverage.build([]))
    assert "| Pass " not in text and "| User's language |" not in text and "| Use case |" not in text


def test_the_pass_and_checkpoint_of_each_finding():
    text = report()
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-error`\n" in text
    assert "- **Pass:** 2 (`fr:fr_CA`)\n" in text  # F002 names no checkpoint
    # an English finding made in pass 2 names its checkpoint of the English pass
    assert "- **Pass:** 2 (`fr:fr_CA`) · checkpoint `submit-dialog` (pass 1)\n" in text


def test_human_review_note():
    assert "A person who reads both English and French must review each one before acting on it" in report()


def test_a_german_run_has_no_french_in_its_report():
    document = json.loads(json.dumps(DOCUMENT).replace("fr:fr_CA", "de:de_DE").replace("fr-CA", "de-DE"))
    document["run"]["target"] = {"language": "de", "locale": "de_DE", "name": "German"}
    events = json.loads(json.dumps(EVENTS).replace('"fr"', '"de"'))
    text = report(document, events, "de")
    assert "A person who reads both English and German must review each one" in text
    assert "- **Appears in:** German version" in text
    assert "- **DE URL:** <https://example.lightning.force.com/lightning/page/home>" in text
    assert "- **DE text:** `` Total : 1,234.50 `h` ``" in text
    assert "### German\n\n1 pages" in text
    assert "### English" in text and "### Other or undeclared language" in text
    # the only French left is what the fixture's agent wrote: a suggested fix, a description and the summary
    stripped = (text.replace("Les heures doivent être un nombre", "").replace("the French timesheet", "")
                .replace("then in French", ""))
    assert not re.search(r"French|Canadian|\bFR\b|fr_", stripped)


def test_a_run_without_a_recorded_target_says_the_target_language():
    run = {k: v for k, v in DOCUMENT["run"].items() if k != "target"}
    text = report({**DOCUMENT, "run": run}, target=None)
    assert "reads both English and the target language must review" in text
    assert "- **TARGET URL:** <https://example.lightning.force.com/lightning/page/home>" in text


def test_summary_table_by_category_and_severity():
    text = report()
    assert "| untranslated_validation | 1 | 0 | 0 | 1 |" in text
    assert "| number_currency_format | 0 | 1 | 0 | 1 |" in text
    assert "| plural | 0 | 0 | 1 | 1 |" in text
    assert "| **Total** | **1** | **1** | **1** | **3** |" in text


def test_one_section_per_finding_with_every_field():
    text = report()
    assert "### F001 · untranslated_validation · high" in text
    assert "- **FR URL:** <https://example.lightning.force.com/lightning/page/home>" in text
    assert "- **Suggested fix:** `Les heures doivent être un nombre`" in text
    assert ("- **Evidence:** [screenshots/checkpoint-p2-timecard-error.png](screenshots/checkpoint-p2-timecard-error.png), "
            "[trajectory.jsonl, entry 41](trajectory.jsonl)") in text
    assert "- **EN URL:** —" in text
    assert "- **Appears in:** English version" in text
    assert "- **Element:** `button \"Enregistrer | fermer\"`" in text


def test_text_with_backticks_stays_intact():
    assert "- **FR text:** `` Total : 1,234.50 `h` ``" in report()
    assert code("a`b") == "``a`b``"
    assert code("line one\nline two") == "`line one ⏎ line two`"
    assert code(None) == "—"


def test_coverage_per_language():
    text = report()
    assert "### English\n\n2 pages · 1 dialogs opened · 0 form submissions" in text
    assert f"| `{HOME}` | `Submit Timecard` | — |" in text
    assert f"| `{TIMECARD}` | — | — |" in text
    assert "### French\n\n1 pages · 1 dialogs opened · 1 form submissions" in text
    assert f"| `{HOME}` | `Submit Timecard` | `form #1`: filled |" in text
    assert "### Other or undeclared language\n\n1 pages" in text
    assert "blocked: 1 (`https://elsewhere.example/x`)" in text


def test_no_findings_and_incomplete_run():
    run = dict(DOCUMENT["run"], status="incomplete", finished_at=None)
    text = render({"run": run, "findings": []}, coverage.build([]))
    assert "No findings were reported." in text
    assert "incomplete: finish was not called" in text
    assert "| Finished | — |" in text
    assert "No pages were reached." in text


def test_budget_exhausted():
    used = dict(DOCUMENT["run"]["budget_used"], tool_calls=120, exhausted="tool_calls")
    text = report(with_run(status="budget_exhausted", budget_used=used))
    assert "| Status | budget exhausted |" in text
    assert "| Budget used | 120/120 tool calls · 6/20 screenshots · 21.5/25 min · limit reached: tool calls |" in text


def test_quick_preset_notice():
    run = dict(DOCUMENT["run"], preset="quick", effort_configured="medium",
               observed=dict(DOCUMENT["run"]["observed"], agent_type="certinia-i18n-explorer:explorer-quick",
                             effort_levels={"medium": 20, "high": 1}, effort_at_stop="medium"))
    text = render({"run": run, "findings": []}, coverage.build([]))
    assert "> **Quick preset.** This run used the quick preset: cheaper and faster, but it finds fewer problems." in text
    assert text.index("Quick preset.") < text.index("## Run")
    assert "| Effort | configured: medium · used: medium (20 responses), high (1 response) · at the agent's stop: medium |" in text
    assert "| Agent | certinia-i18n-explorer:explorer-quick |" in text
    assert "$" not in text
    assert "Quick preset" not in report()
    assert "Opus preset" not in text


@pytest.mark.parametrize("preset", ["opus-low", "opus-medium"])
def test_opus_preset_notice(preset):
    run = dict(DOCUMENT["run"], preset=preset, model_configured="claude-opus-5-5",
               effort_configured=PRESETS[preset].effort,
               observed=dict(DOCUMENT["run"]["observed"], agent_type=f"certinia-i18n-explorer:{PRESETS[preset].agent}"))
    text = render({"run": run, "findings": []}, coverage.build([]))
    assert (f"> **Opus preset.** This run used the {preset} preset, on Claude Opus: it uses a "
            "subscription's usage limits faster and takes longer.") in text
    assert text.index("Opus preset.") < text.index("## Run")
    assert f"| Agent | certinia-i18n-explorer:explorer-{preset} |" in text
    assert "Quick preset" not in text
    assert "$" not in text
    assert "Opus preset" not in report()


@pytest.mark.parametrize("preset", list(PRESETS))
def test_an_agent_that_does_not_match_the_preset_is_flagged(preset):
    expected = f"certinia-i18n-explorer:{PRESETS[preset].agent}"
    for name, other in PRESETS.items():
        agent = f"certinia-i18n-explorer:{other.agent}"
        run = dict(DOCUMENT["run"], preset=preset, observed=dict(DOCUMENT["run"]["observed"], agent_type=agent))
        text = render({"run": run, "findings": []}, coverage.build([]))
        if name == preset:
            assert f"| Agent | {agent} |" in text
        else:
            assert f"| Agent | {agent} (does not match the {preset} preset, which runs {expected}) |" in text


def test_browser_row_without_a_browser():
    text = render({"run": dict(DOCUMENT["run"], browser=None), "findings": []}, coverage.build([]))
    assert "| Browser | — |" in text
    text = render({"run": {key: value for key, value in DOCUMENT["run"].items() if key != "browser"},
                   "findings": []}, coverage.build([]))
    assert "| Browser | — |" in text


def test_browser_row_shows_the_mode():
    browser = dict(DOCUMENT["run"]["browser"], mode="headed")
    text = render({"run": dict(DOCUMENT["run"], browser=browser), "findings": []}, coverage.build([]))
    assert "| Browser | Chromium 141.0.7390.37 (Playwright 1.56.0) · headed · 1920×1080 |" in text


def test_values_that_were_not_observed():
    text = render({"run": dict(DOCUMENT["run"], observed=None), "findings": []}, coverage.build([]))
    assert "| Model | configured: claude-sonnet-5-5 · used: not observed |" in text
    assert "| Effort | configured: high · used: not observed |" in text
    assert "| Agent |" not in text
    observed = dict(DOCUMENT["run"]["observed"], models=None, effort_levels=None, effort_at_stop=None)
    text = render({"run": dict(DOCUMENT["run"], observed=observed), "findings": []}, coverage.build([]))
    assert "| Effort | configured: high · used: not observed |" in text
    assert "| Agent | certinia-i18n-explorer:explorer |" in text


def test_the_site_row_shows_the_lightning_origin_and_the_my_domain_it_was_opened_from():
    assert "| Site | <https://example.lightning.force.com> (opened from <https://example.my.salesforce.com>) |" in report()
    same = with_run(typed_origin="https://example.lightning.force.com")
    assert "| Site | <https://example.lightning.force.com> |" in report(same)
    older = {**DOCUMENT, "run": {k: v for k, v in DOCUMENT["run"].items() if not k.endswith("_origin")}}
    assert "| Site |" not in report(older)
