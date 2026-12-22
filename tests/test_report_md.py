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
SUBMIT = ["Submit Timecard"]
EVENTS = [
    {"seq": 0, "tool": "start_run", "pass": 1},
    {"seq": 1, "tool": "checkpoint", "pass": 1, "checkpoint": "timecard-empty", "dialog_open": False},
    {"seq": 2, "tool": "click", "pass": 1, "dialog_open": True, "dialogs": ["section"], "dialog_titles": SUBMIT},
    {"seq": 3, "tool": "checkpoint", "pass": 1, "checkpoint": "submit-dialog", "dialog_open": True,
     "dialogs": ["section"], "dialog_titles": SUBMIT},
    {"seq": 4, "tool": "click", "pass": 1, "dialog_open": False, "blocked_navigations": ["https://elsewhere.example/x"],
     "toasts": [{"kind": "success", "title": "", "message": "Timecards submitted successfully."}]},
    {"seq": 5, "tool": "checkpoint", "pass": 1, "checkpoint": "only-in-english", "dialog_open": False},
    {"seq": 6, "tool": "next_pass", "pass": 2},
    {"seq": 7, "tool": "checkpoint", "pass": 2, "checkpoint": "timecard-empty", "dialog_open": False},
    {"seq": 8, "tool": "click", "pass": 2, "dialog_open": True, "dialogs": ["section"], "dialog_titles": ["Soumettre"]},
    {"seq": 9, "tool": "checkpoint", "pass": 2, "checkpoint": "submit-dialog", "dialog_open": True,
     "dialogs": ["section"], "dialog_titles": ["Soumettre"]},
    {"seq": 10, "tool": "click", "pass": 2, "dialog_open": False,
     "toasts": [{"kind": "success", "title": "", "message": "Cartes soumises."}]},
    {"seq": 11, "tool": "report_finding", "pass": 2},
]


def report(document=DOCUMENT, events=EVENTS, target="fr") -> str:
    return render(document, coverage.build(events))


def with_run(**changes) -> dict:
    return {**DOCUMENT, "run": {**DOCUMENT["run"], **changes}}


def test_run_metadata():
    text = report()
    assert text.startswith("# UC-01 · French (fr:fr_CA)\n")
    for row in ("| Org | `example.my.salesforce.com` |",
                "| Use case | UC-01: Create a timecard for the current week from an assignment |",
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


SKIPPED = [{"passes": [2, 1], "step": "Log out | log in", "reason": "log out is off limits"},
           {"passes": [2], "step": "Submit", "reason": "the budget"}]
DELETED = [{"passes": [1, 2], "row": "Analysis", "saved": True}, {"passes": [1], "row": "Testing", "saved": False}]


def test_skipped_steps_and_deleted_rows_stand_between_the_run_table_and_the_summary():
    text = report(with_run(skipped_steps=SKIPPED, deleted_rows=DELETED))
    assert "| Status | completed · some use case steps not done (see below) |" in text
    assert ("### Use case steps not done\n\n| Step | Pass | Reason |\n|---|---|---|\n"
            "| Log out &#124; log in | 1, 2 | log out is off limits |\n| Submit | 2 | the budget |\n") in text
    assert ("### Rows the agent deleted\n\n| Row | Pass | Saved before |\n|---|---|---|\n"
            "| Analysis | 1, 2 | yes |\n| Testing | 1 | no |\n") in text
    assert (text.index("| Run ID |") < text.index("### Use case steps") < text.index("### Rows the agent deleted")
            < text.index("**Agent's summary:**"))


@pytest.mark.parametrize("text, shown", [
    ("Analysis \\| Pilot", "Analysis &#92;&#124; Pilot"), ("a\r\nb\rc\n\nd", "a b c d"), ("<b>&", "&lt;b>&amp;")])
def test_the_agents_text_cannot_break_its_table(text, shown):
    out = report(with_run(skipped_steps=[{"passes": [1], "step": text, "reason": text}],
                          deleted_rows=[{"passes": [2], "row": text, "saved": True}]))
    assert f"| {shown} | 1 | {shown} |\n" in out and f"| {shown} | 2 | yes |\n" in out


@pytest.mark.parametrize("step, reason, shown", [
    ("Save the time sheet and logout.", "rule", True), ("Log in again", "never logged out", True),
    ("Sign-out", "rule", True), ("Submit", "the budget", False), ("Log in", "the button timed out", False)])
def test_a_log_out_not_done_says_why_a_run_never_logs_out(step, reason, shown):
    out = report(with_run(skipped_steps=[{"passes": [1], "step": step, "reason": reason}]))
    assert ("\n\nA run never logs out: it signs in with the saved `sf` CLI login, without a password or 2FA code" in out) is shown


def test_empty_lists_show_nothing_and_a_list_not_given_says_so():
    text = report()
    assert "not done" not in text and "agent deleted" not in text
    run = {k: v for k, v in DOCUMENT["run"].items() if k not in ("skipped_steps", "deleted_rows")}
    text = report({**DOCUMENT, "run": run})
    assert "**Use case steps not done:** not reported by the agent." in text
    assert "**Rows the agent deleted:** not reported by the agent." in text


def test_a_run_without_passes_has_no_pass_column():
    run = {k: v for k, v in DOCUMENT["run"].items() if k != "passes"}
    text = report({**DOCUMENT, "run": {**run, "skipped_steps": SKIPPED[1:], "deleted_rows": DELETED[1:]}})
    assert "| Step | Reason |\n|---|---|\n| Submit | the budget |" in text
    assert "| Row | Saved before |\n|---|---|\n| Testing | no |" in text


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


def test_a_start_that_failed_before_its_first_pass_still_says_the_language_is_not_restored():
    """The start switched the language, failed (an Approved adjust), and the restore failed too: no pass."""
    text = report(with_run(passes=[], language_restored=False, status="incomplete"))
    assert "| Pass 1 | `" not in text and "| User's language | `de:de_DE` · NOT restored: set it back by hand |" in text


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
    assert "- **DE text:** `` Total : 1,234.50 `h` ``" in text
    assert "| Checkpoint | Pass 1 (`en_US:en_CA`) | Pass 2 (`de:de_DE`) | Note |" in text
    # the only French left is what the fixture's agent wrote: a suggested fix, a description and the summary
    stripped = (text.replace("Les heures doivent être un nombre", "").replace("the French timesheet", "")
                .replace("then in French", ""))
    assert not re.search(r"French|Canadian|\bFR\b|fr_", stripped)


def test_a_run_without_a_recorded_target_says_the_target_language():
    run = {k: v for k, v in DOCUMENT["run"].items() if k != "target"}
    text = report({**DOCUMENT, "run": run}, target=None)
    assert "reads both English and the target language must review" in text


def test_summary_table_by_category_and_severity():
    text = report()
    assert "| untranslated_validation | 1 | 0 | 0 | 1 |" in text
    assert "| number_currency_format | 0 | 1 | 0 | 1 |" in text
    assert "| plural | 0 | 0 | 1 | 1 |" in text
    assert "| **Total** | **1** | **1** | **1** | **3** |" in text


def test_one_section_per_finding_with_every_field():
    text = report()
    assert "### F001 · untranslated_validation · high" in text
    assert "- **Suggested fix:** `Les heures doivent être un nombre`" in text
    assert ("- **Evidence:** [screenshots/checkpoint-p2-timecard-error.png](screenshots/checkpoint-p2-timecard-error.png), "
            "[trajectory.jsonl, entry 41](trajectory.jsonl)") in text
    assert "- **Appears in:** English version" in text
    assert "- **Element:** `button \"Enregistrer | fermer\"`" in text


def test_text_with_backticks_stays_intact():
    assert "- **FR text:** `` Total : 1,234.50 `h` ``" in report()
    assert code("a`b") == "``a`b``"
    assert code("line one\nline two") == "`line one ⏎ line two`"
    assert code(None) == "—"


def test_coverage_is_the_salesforce_one():
    text = report()
    assert "| Checkpoint | Pass 1 (`en_US:en_CA`) | Pass 2 (`fr:fr_CA`) | Note |" in text
    assert "| `timecard-empty` | ✓ | ✓ |  |" in text
    assert "| `only-in-english` | ✓ | — | only in pass 1 |" in text
    # dialogs by title and toasts: the n-th one of each pass on row n
    assert "| # | Pass 1 | Pass 2 |\n|--:|---|---|\n| 1 | `Submit Timecard` | `Soumettre` |" in text
    assert "| 1 | success: `Timecards submitted successfully.` | success: `Cartes soumises.` |" in text
    assert ("| Tool | Pass 1 | Pass 2 |\n|---|---:|---:|\n| `click` | 2 | 2 |\n| `checkpoint` | 3 | 2 |\n"
            "| `next_pass` |  | 1 |\n| `report_finding` |  | 1 |\n| **Total** | **5** | **6** |") in text
    assert "blocked: 1 (`https://elsewhere.example/x`)" in text
    for gone in ("form submissions", "| Page |", "Forms submitted", "pages ·", "`section`"):
        assert gone not in text, gone


def test_a_dialog_without_a_title_is_named_by_its_element():
    events = [{"seq": 1, "tool": "click", "pass": 1, "dialog_open": True, "dialogs": ["section"],
               "dialog_titles": [""]}]
    assert "| 1 | `(untitled: section)` |" in report(events=events)


def test_a_dialog_open_over_several_calls_counts_once():
    events = [{"seq": n, "tool": "click", "pass": 1, "dialog_open": True, "dialogs": ["s"], "dialog_titles": ["Save"]}
              for n in (1, 2, 3)]
    text = report(events=events)
    assert "| 1 | `Save` |" in text and "| 2 |" not in text.split("### Dialogs seen")[1].split("###")[0]


def test_no_findings_and_incomplete_run():
    run = dict(DOCUMENT["run"], status="incomplete", finished_at=None)
    text = render({"run": run, "findings": []}, coverage.build([]))
    assert "No findings were reported." in text
    assert "incomplete: finish was not called" in text
    assert "| Finished | — |" in text
    assert "No calls were recorded." in text


def test_budget_exhausted():
    used = dict(DOCUMENT["run"]["budget_used"], tool_calls=120, exhausted="tool_calls")
    text = report(with_run(status="budget_exhausted", budget_used=used))
    assert "| Status | budget exhausted |" in text
    assert "| Budget used | 120/120 tool calls · 6/20 screenshots · 21.5/25 min · limit reached: tool calls |" in text


WRAP_UP = {"limit": "time", "tool_call": 95, "minutes": 22.72}


def with_wrap_up(status="completed", exhausted=None, wrap_up=WRAP_UP, **changes) -> dict:
    used = dict(DOCUMENT["run"]["budget_used"], exhausted=exhausted, wrap_up=wrap_up)
    return with_run(status=status, budget_used=used, **changes)


@pytest.mark.parametrize("limit, name", [("time", "time"), ("tool_calls", "tool call"), ("screenshots", "screenshot")])
def test_a_run_told_to_wrap_up_says_so_in_the_status_and_when_in_the_budget(limit, name):
    text = report(with_wrap_up(wrap_up=dict(WRAP_UP, limit=limit)))
    assert f"| Status | completed · told to wrap up near the {name} limit, coverage may be incomplete |" in text
    assert "· 21.5/25 min · told to wrap up at call 95 (22.72 min) |" in text


def test_a_wrap_up_stands_before_the_steps_not_done():
    assert ("| Status | completed · told to wrap up near the time limit, coverage may be incomplete · some use case "
            "steps not done (see below) |") in report(with_wrap_up(skipped_steps=SKIPPED))


def test_a_wrap_up_leaves_the_other_statuses_as_they_are():
    text = report(with_wrap_up(status="budget_exhausted", exhausted="time"))
    assert "| Status | budget exhausted |" in text and "min · limit reached: time |" in text
    text = report(with_wrap_up(status="incomplete"))
    assert "| Status | incomplete: finish was not called" in text and "near the" not in text
    assert "min · told to wrap up at call 95 (22.72 min) |" in text


def test_a_document_older_than_the_wrap_up_field_renders_the_same():
    used = {k: v for k, v in DOCUMENT["run"]["budget_used"].items() if k != "wrap_up"}
    assert report(with_run(budget_used=used)) == report()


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


def test_the_calls_table_follows_the_servers_tool_order_and_leaves_zero_empty():
    from certinia_i18n_explorer.coverage import BOOKKEEPING, TOOL_ORDER
    from certinia_i18n_explorer.findings import load_schema
    from certinia_i18n_explorer.session import input_schemas
    assert list(TOOL_ORDER) == [t for t in input_schemas(load_schema()) if t != "start_run"]
    assert "start_run" in BOOKKEEPING and set(BOOKKEEPING) - {"start_run"} <= set(TOOL_ORDER)
    events = [{"seq": i, "tool": tool, "pass": n} for i, (tool, n) in enumerate(
        [("checkpoint", 1), ("press", 2), ("click", 1), ("navigate", 1), ("read_page", 2), ("click", 1)])]
    text = report(events=events)
    rows = [line.split(" | ")[0].strip("| ").strip("`") for line in text.split("### Calls")[1].splitlines()
            if line.startswith("| `")]
    assert rows == ["navigate", "read_page", "click", "press", "checkpoint"]
    assert "| `navigate` | 1 |  |" in text and "| `press` |  | 1 |" in text
    assert "| **Total** | **4** | **2** |" in text


def test_the_calls_table_adds_up_to_the_budget_used():
    # every call the budget counts is a row (next_pass, report_finding and finish too); start_run is not counted
    tools = [("start_run", 1), ("read_page", 1), ("checkpoint", 1), ("next_pass", 2), ("report_finding", 2),
             ("report_finding", 2), ("checkpoint", 2), ("finish", 2)]
    events = [{"seq": i, "tool": tool, "pass": n} for i, (tool, n) in enumerate(tools)]
    used = dict(DOCUMENT["run"]["budget_used"], tool_calls=7)
    text = report(with_run(budget_used=used), events=events)
    rows = [line.split(" | ")[0].strip("| ").strip("`") for line in text.split("### Calls")[1].splitlines()
            if line.startswith("| `")]
    assert rows == ["read_page", "checkpoint", "next_pass", "report_finding", "finish"]
    assert "| `report_finding` |  | 2 |" in text and "| **Total** | **2** | **5** |" in text
    assert "| Budget used | 7/120 tool calls" in text  # the table's total, 2 + 5, is the run's count
