import json
import re
from pathlib import Path

import pytest

from certinia_i18n_explorer import coverage
from certinia_i18n_explorer.options import PRESETS
from certinia_i18n_explorer.report_md import code, render

DOCUMENT = json.loads((Path(__file__).parent / "fixtures" / "findings.json").read_text(encoding="utf-8"))
EVENTS = [
    {"seq": 0, "tool": "start_run", "path": "/", "lang": "en"},
    {"seq": 1, "tool": "click", "path": "/fr/", "lang": "fr-CA", "dialog_open": False},
    {"seq": 2, "tool": "click", "path": "/fr/contact", "lang": "fr-CA", "dialog_open": True,
     "dialogs": ["help-dialog"]},
    {"seq": 3, "tool": "click", "path_before": "/fr/contact", "lang_before": "fr-CA", "path": "/fr/contact",
     "lang": "fr-CA", "submit": {"form_index": 0, "form_testid": "contact-form", "fill": "empty"}},
    {"seq": 4, "tool": "press", "path_before": "/fr/contact", "lang_before": "fr-CA", "path": "/fr/merci",
     "lang": "fr-CA", "submit": {"form_index": 0, "form_testid": None, "fill": "filled"}},
    {"seq": 5, "tool": "click", "path": "/en/", "lang": "en", "blocked_navigations": ["https://social.example/x"]},
    {"seq": 6, "tool": "navigate", "path": "/legacy", "lang": None},
    {"seq": 7, "tool": "report_finding"},
]


def report() -> str:
    return render(DOCUMENT, coverage.build(EVENTS, "fr"))


def test_run_metadata():
    text = report()
    assert text.startswith("# i18n-explorer report: https://site.example/")
    for row in ("| Target | <https://site.example/> |", "| Status | completed |",
                "| Duration | 21 min 30 s |", "| Preset | default |",
                "| Model | configured: claude-sonnet-5 · used: claude-sonnet-5 (21 responses) |",
                "| Effort | configured: high · used: high (21 responses) · at the agent's stop: high |",
                "| Agent | certinia-i18n-explorer:explorer |",
                "| Browser | Chromium 141.0.7390.37 (Playwright 1.56.0) · headless · 1920×1080 |",
                "| Plugin version | 0.1.0 |",
                "| Budget used | 97/120 tool calls · 6/20 screenshots · 21.5/25 min |",
                "| Started | 2026-01-01 12:00:00 -0500 |"):
        assert row in text
    assert "**Agent's summary:** Covered the home" in text
    assert "cost" not in text.lower()


def test_the_pass_rows_count_in_the_singular_and_the_plural():
    passes = [{"pass": 1, "pass_lang": "en_US:en_CA", "checkpoints": ["a"], "deleted_timecards": [], "rejected_timecards": [], "adjusted_timecards": [],
               "canceled_timecards": []},
              {"pass": 2, "pass_lang": "fr:fr_CA", "checkpoints": ["a", "b"], "deleted_timecards": ["aHW1", "aHW2"], "rejected_timecards": ["aHW2"],
               "adjusted_timecards": ["aHW3"], "canceled_timecards": ["aHW4"]}]
    document = {**DOCUMENT, "run": {**DOCUMENT["run"], "passes": passes,
                                    "language_original": "en_US:en_CA", "language_restored": True}}
    text = render(document, coverage.build(EVENTS))
    assert "| Pass 1 | `en_US:en_CA` · 1 checkpoint · 0 timecards deleted before it |" in text
    assert ("| Pass 2 | `fr:fr_CA` · 2 checkpoints · 2 timecards deleted, 1 of them rejected first, "
            "1 adjusted to Canceled, 1 Canceled left before it |") in text
    one = {**passes[1], "deleted_timecards": ["aHW1"], "rejected_timecards": []}
    assert "1 timecard deleted, 1 adjusted" in render({**document, "run": {**document["run"], "passes": [one]}},
                                                     coverage.build(EVENTS))


def test_human_review_note():
    assert "A person who reads both English and French must review each one before acting on it" in report()


def test_a_german_run_has_no_french_in_its_report():
    target = {"language": "de", "locale": "de_DE", "name": "German"}
    document = json.loads(json.dumps(DOCUMENT).replace("/fr/", "/de/"))
    document["run"]["target"] = target
    document["run"]["passes"] = [{"pass": 2, "pass_lang": "de:de_DE", "checkpoints": [], "deleted_timecards": []}]
    events = json.loads(json.dumps(EVENTS).replace("/fr/", "/de/").replace("fr-CA", "de-DE"))
    text = render(document, coverage.build(events, "de"))
    assert "A person who reads both English and German must review each one" in text
    assert "- **Appears in:** German version" in text
    assert "- **DE URL:** <https://site.example/de/contact>" in text
    assert "- **DE text:** `` Total : $1,234.50 `net` ``" in text
    assert "### German\n\n3 pages" in text
    assert "### English" in text and "### Other or undeclared language" in text
    # the only French left is what the fixture's own findings quote in their descriptions and fixes
    stripped = text.replace("Veuillez entrer une adresse courriel valide", "").replace("French contact form", "")
    assert not re.search(r"French|Canadian|\bFR\b|fr_", stripped)


def test_a_run_without_a_recorded_target_says_the_target_language():
    run = {k: v for k, v in DOCUMENT["run"].items() if k != "target"}
    text = render({**DOCUMENT, "run": run}, coverage.build(EVENTS))
    assert "reads both English and the target language must review" in text
    assert "- **TARGET URL:** <https://site.example/fr/contact>" in text


def test_summary_table_by_category_and_severity():
    text = report()
    assert "| untranslated_validation | 1 | 0 | 0 | 1 |" in text
    assert "| number_currency_format | 0 | 1 | 0 | 1 |" in text
    assert "| **Total** | **1** | **1** | **1** | **3** |" in text


def test_one_section_per_finding_with_every_field():
    text = report()
    assert "### F001 · untranslated_validation · high" in text
    assert "- **FR URL:** <https://site.example/fr/contact>" in text
    assert "- **EN URL:** <https://site.example/en/contact>" in text
    assert "- **Suggested fix:** `Veuillez entrer une adresse courriel valide`" in text
    assert ("- **Evidence:** [screenshots/014.png](screenshots/014.png), "
            "[trajectory.jsonl, entry 14](trajectory.jsonl)") in text
    assert "- **EN URL:** —" in text
    assert "- **Appears in:** English version" in text


def test_text_with_backticks_stays_intact():
    assert "- **FR text:** `` Total : $1,234.50 `net` ``" in report()
    assert code("a`b") == "``a`b``"
    assert code("line one\nline two") == "`line one ⏎ line two`"
    assert code(None) == "—"


def test_coverage_per_language():
    text = report()
    assert "### French\n\n3 pages · 1 dialogs opened · 2 form submissions" in text
    assert "| `/fr/contact` | `help-dialog` | `contact-form`: empty; `form #1`: filled |" in text
    assert "### English\n\n2 pages · 0 dialogs opened · 0 form submissions" in text
    assert "### Other or undeclared language" in text
    assert "blocked: 1 (`https://social.example/x`)" in text


def test_no_findings_and_incomplete_run():
    run = dict(DOCUMENT["run"], status="incomplete", finished_at=None)
    text = render({"run": run, "findings": []}, coverage.build([]))
    assert "No findings were reported." in text
    assert "incomplete: finish was not called" in text
    assert "| Finished | — |" in text
    assert "No pages were reached." in text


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
    assert "| Model | configured: claude-sonnet-5 · used: not observed |" in text
    assert "| Effort | configured: high · used: not observed |" in text
    assert "| Agent |" not in text
    observed = dict(DOCUMENT["run"]["observed"], models=None, effort_levels=None, effort_at_stop=None)
    text = render({"run": dict(DOCUMENT["run"], observed=observed), "findings": []}, coverage.build([]))
    assert "| Effort | configured: high · used: not observed |" in text
    assert "| Agent | certinia-i18n-explorer:explorer |" in text


def test_the_site_row_shows_the_effective_origin_and_the_typed_one_when_it_differs():
    assert "| Site | <https://www.site.example> (the base URL redirected there from <https://site.example>) |" in report()
    same = {**DOCUMENT, "run": {**DOCUMENT["run"], "effective_origin": "https://site.example"}}
    assert "| Site | <https://site.example> |" in render(same, coverage.build(EVENTS))
    older = {**DOCUMENT, "run": {k: v for k, v in DOCUMENT["run"].items() if not k.endswith("_origin")}}
    assert "| Site |" not in render(older, coverage.build(EVENTS))
