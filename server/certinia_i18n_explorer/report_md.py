"""report.md: a pure renderer from the findings document and coverage to markdown.

No I/O here, so another format (HTML) can be added next to it from the same inputs.
All links are relative to the run folder, where report.md is written.
"""

import re
from datetime import datetime
from typing import Any

from .coverage import primary_of
from .options import PRESETS

SEVERITIES = ("high", "medium", "low")
OTHER_LANGUAGE = "Other or undeclared language"
DEFAULT_TARGET = "the target language"  # a run without run.target
STATUS_TEXT = {
    "completed": "completed",
    "budget_exhausted": "budget exhausted",
    "incomplete": "incomplete: finish was not called (the run is still in progress, or the agent "
                  "stopped early); the findings recorded so far are included",
}
LIMIT_NAMES = {"tool_calls": "tool calls", "screenshots": "screenshots", "time": "time"}
REVIEW_NOTE = ("> **Review required.** These findings were produced by an AI agent. They are not "
               "deterministic and may be incomplete or wrong. A person who reads both English and "
               "{target} must review each one before acting on it.")
QUICK_NOTE = ("> **Quick preset.** This run used the quick preset: cheaper and faster, but it finds "
              "fewer problems. For a full check, use `/i18n-explore` (the default preset).")
OPUS_NOTE = ("> **Opus preset.** This run used the {preset} preset, on Claude Opus: it uses a "
             "subscription's usage limits faster and takes longer.")
PRESET_NOTES = {"quick": QUICK_NOTE, "opus-low": OPUS_NOTE, "opus-medium": OPUS_NOTE}
NOT_OBSERVED = "not observed"


def code(text: str | None) -> str:
    """Inline code that survives backticks and line breaks in the text."""
    if text is None or text == "":
        return "—"
    flat = re.sub(r"\s*\n\s*", " ⏎ ", text)
    longest = max((len(m) for m in re.findall(r"`+", flat)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if flat.startswith("`") or flat.endswith("`") else ""
    return f"{fence}{pad}{flat}{pad}{fence}"


def cell(text: Any) -> str:
    """Plain text safe inside a table cell."""
    return str(text).replace("|", "\\|").replace("\n", " ")


def link(url: str | None) -> str:
    return f"<{url}>" if url else "—"


def _when(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M:%S %z").strip()
    except ValueError:
        return iso


def _duration(seconds: float) -> str:
    minutes, secs = divmod(int(round(seconds)), 60)
    return f"{minutes} min {secs:02d} s"


def _evidence(paths: list[str]) -> str:
    items = []
    for path in paths:
        target = path.split("#", 1)[0]
        label = path.replace("#seq=", ", entry ") if "#seq=" in path else path
        items.append(f"[{label}]({target})")
    return ", ".join(items) or "—"


def _counted(counts: dict[str, int] | None) -> str:
    if not counts:
        return NOT_OBSERVED
    return ", ".join(f"{value} ({n} {'response' if n == 1 else 'responses'})" for value, n in counts.items())


def _model_and_effort(run: dict[str, Any]) -> list[tuple[str, str]]:
    """Configured values next to what the explorer was observed to use."""
    observed = run.get("observed") or {}
    model = f"configured: {run['model_configured']} · used: {_counted(observed.get('models'))}"
    effort = f"configured: {run.get('effort_configured') or '—'} · used: {_counted(observed.get('effort_levels'))}"
    if observed.get("effort_at_stop"):
        effort += f" · at the agent's stop: {observed['effort_at_stop']}"
    rows = [("Model", model), ("Effort", effort)]
    agent = observed.get("agent_type")
    preset = PRESETS.get(run.get("preset") or "")
    if agent:
        expected = f"certinia-i18n-explorer:{preset.agent}" if preset else agent
        if agent != expected:
            agent += f" (does not match the {run['preset']} preset, which runs {expected})"
        rows.append(("Agent", agent))
    return rows


def _browser(run: dict[str, Any]) -> str:
    browser = run.get("browser")
    if not browser:
        return "—"
    viewport = browser["viewport"]
    return (f"Chromium {browser['version']} (Playwright {browser['playwright_version']}) · {browser['mode']} · "
            f"{viewport['width']}×{viewport['height']}")


def _site(run: dict[str, Any]) -> list[tuple[str, str]]:
    """The origin the browser was locked to, and the base URL's own when they differ."""
    effective, typed = run.get("effective_origin"), run.get("typed_origin")
    if not effective:
        return []
    text = link(effective)
    if typed and typed != effective:
        text += f" (the base URL redirected there from {link(typed)})"
    return [("Site", text)]


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _cleanup(p: dict[str, Any]) -> str:
    """What the cleanup before a pass did to the week's timecards."""
    parts = [f"{_count(len(p['deleted_timecards']), 'timecard')} deleted"]
    if p.get("rejected_timecards"):
        parts.append(f"{len(p['rejected_timecards'])} of them rejected first")
    if p.get("adjusted_timecards"):
        parts.append(f"{len(p['adjusted_timecards'])} adjusted to Canceled")
    if p.get("canceled_timecards"):
        parts.append(f"{len(p['canceled_timecards'])} Canceled left")
    return ", ".join(parts)


def _locale(p: dict[str, Any]) -> str:
    return f" · browser locale {code(p['browser_locale'])}" if p.get("browser_locale") else ""


def _passes(run: dict[str, Any]) -> list[tuple[str, str]]:
    """A run with two passes: the language of each, what was cleaned before it, and the restore."""
    if not run.get("passes"):
        return []
    rows = [(f"Pass {p['pass']}", f"{code(p['pass_lang'])}{_locale(p)} · {_count(len(p['checkpoints']), 'checkpoint')} · "
                                  f"{_cleanup(p)} before it")
            for p in run["passes"]]
    restored = run.get("language_restored")
    state = {True: "restored", False: "NOT restored: set it back by hand", None: "not restored yet"}[restored]
    return [*rows, ("User's language", f"{code(run.get('language_original'))} · {state}")]


def _metadata(run: dict[str, Any], count: int) -> list[str]:
    used, lim = run["budget_used"], run["limits"]
    exhausted = f" · limit reached: {LIMIT_NAMES.get(used['exhausted'], used['exhausted'])}" if used["exhausted"] else ""
    rows = [
        ("Target", link(run["base_url"])),
        *([("Use case", f"{run['usecase']['id']}: {run['usecase']['title']}")] if run.get("usecase") else []),
        *_site(run),
        ("Status", STATUS_TEXT.get(run["status"], run["status"])),
        ("Started", _when(run["started_at"])),
        ("Finished", _when(run["finished_at"])),
        ("Duration", _duration(run["duration_s"])),
        ("Budget used", f"{used['tool_calls']}/{lim['max_tool_calls']} tool calls · "
                        f"{used['screenshots']}/{lim['max_screenshots']} screenshots · "
                        f"{used['minutes']:g}/{lim['max_minutes']:g} min{exhausted}"),
        *_passes(run),
        ("Preset", run.get("preset") or "—"),
        *_model_and_effort(run),
        ("Browser", _browser(run)),
        ("Plugin version", run["plugin_version"]),
        ("Findings", str(count)),
        ("Run ID", run["run_id"]),
    ]
    return ["| | |", "|---|---|", *(f"| {k} | {cell(v)} |" for k, v in rows)]


def _summary_table(findings: list[dict[str, Any]]) -> list[str]:
    if not findings:
        return ["No findings were reported."]
    counts: dict[str, dict[str, int]] = {}
    for f in findings:
        counts.setdefault(f["category"], dict.fromkeys(SEVERITIES, 0))[f["severity"]] += 1
    order = sorted(counts, key=lambda c: (-sum(counts[c].values()), c))
    lines = ["| Category | High | Medium | Low | Total |", "|---|---:|---:|---:|---:|"]
    for category in order:
        c = counts[category]
        lines.append(f"| {category} | {c['high']} | {c['medium']} | {c['low']} | {sum(c.values())} |")
    totals = {s: sum(counts[c][s] for c in counts) for s in SEVERITIES}
    lines.append(f"| **Total** | **{totals['high']}** | **{totals['medium']}** | **{totals['low']}** | "
                 f"**{len(findings)}** |")
    return lines


def target_name(run: dict[str, Any]) -> str:
    """The run's target language as a name (German), or a neutral phrase when the run did not record one."""
    return (run.get("target") or {}).get("name") or DEFAULT_TARGET


def target_label(run: dict[str, Any]) -> str:
    """The short label of the target language in field names: DE for de_DE, ZH for zh_CN; TARGET if unknown."""
    return primary_of((run.get("target") or {}).get("language")).upper() or "TARGET"


def _finding(f: dict[str, Any], run: dict[str, Any]) -> list[str]:
    where = target_name(run) if f["locale"] == "target" else "English"
    label = target_label(run)
    checkpoint = ""
    if f.get("checkpoint"):
        checkpoint = f" · checkpoint {code(f['checkpoint'])}"
        if f.get("checkpoint_pass") not in (None, f.get("pass")):
            checkpoint += f" (pass {f['checkpoint_pass']})"
    in_pass = [f"- **Pass:** {f['pass']} ({code(f['pass_lang'])}){checkpoint}"] if "pass" in f else []
    return [
        f"### {f['id']} · {f['category']} · {f['severity']}",
        "",
        f"{f['description']}",
        "",
        f"- **Appears in:** {where} version",
        *in_pass,
        f"- **{label} URL:** {link(f['target_url'])}",
        f"- **EN URL:** {link(f['en_url'])}",
        f"- **Element:** {code(f['element'])}",
        f"- **EN text:** {code(f['en_text'])}",
        f"- **{label} text:** {code(f['target_text'])}",
        f"- **Suggested fix:** {code(f['suggested_fix'])}",
        f"- **Evidence:** {_evidence(f['evidence'])}",
    ]


def _coverage(coverage: dict[str, Any], run: dict[str, Any]) -> list[str]:
    names = {"en": "English", primary_of((run.get("target") or {}).get("language")): target_name(run)}
    lines = ["Taken from the trajectory: the pages and states the agent reached, by the page's declared "
             "language. There is no site map, so pages the agent did not reach are not listed."]
    languages = coverage.get("languages") or {}
    if not languages:
        lines += ["", "No pages were reached."]
    for lang, data in languages.items():
        pages = data["pages"]
        lines += ["", f"### {names.get(lang) or (OTHER_LANGUAGE if lang == 'other' else lang)}", "",
                  f"{len(pages)} pages · {data['dialogs_opened']} dialogs opened · "
                  f"{data['forms_submitted']} form submissions", "",
                  "| Page | Dialogs opened | Forms submitted |", "|---|---|---|"]
        for page in pages:
            dialogs = ", ".join(code(d) for d in page["dialogs"]) or "—"
            forms = "; ".join(f"{code(f['form'])}: {', '.join(f['submitted'])}" for f in page["forms"]) or "—"
            lines.append(f"| {code(page['path'])} | {cell(dialogs)} | {cell(forms)} |")
    blocked = coverage.get("blocked_navigations") or []
    if blocked:
        lines += ["", f"Navigations to other sites that were blocked: {len(blocked)} "
                      f"({', '.join(code(u) for u in blocked[:10])}{', …' if len(blocked) > 10 else ''})"]
    return lines


def render(document: dict[str, Any], coverage: dict[str, Any]) -> str:
    run, findings = document["run"], document["findings"]
    lines = [f"# i18n-explorer report: {run['base_url']}", "", REVIEW_NOTE.format(target=target_name(run)), ""]
    if run.get("preset") in PRESET_NOTES:
        lines += [PRESET_NOTES[run["preset"]].format(preset=run["preset"]), ""]
    lines += ["## Run", "", *_metadata(run, len(findings))]
    if run.get("finish_summary"):
        lines += ["", "**Agent's summary:** " + run["finish_summary"].strip()]
    lines += ["", "## Summary", "", *_summary_table(findings)]
    if findings:
        lines += ["", "## Findings"]
        for f in findings:
            lines += ["", *_finding(f, run)]
    lines += ["", "## Coverage", "", *_coverage(coverage, run), ""]
    return "\n".join(lines)
