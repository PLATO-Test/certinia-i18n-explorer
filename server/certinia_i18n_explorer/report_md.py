"""report.md: a pure renderer from the findings document and the trajectory's coverage to markdown.

No I/O here, so another format (HTML) can be added next to it from the same inputs.
All links are relative to the run folder, where report.md is written.
"""

import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from .coverage import TOOL_ORDER, primary_of
from .options import PRESETS

SEVERITIES = ("high", "medium", "low")
DEFAULT_TARGET = "the target language"  # a run without run.target
STATUS_TEXT = {
    "completed": "completed",
    "budget_exhausted": "budget exhausted",
    "incomplete": "incomplete: finish was not called (the run is still in progress, or the agent "
                  "stopped early); the findings recorded so far are included",
}
LIMIT_NAMES = {"tool_calls": "tool calls", "screenshots": "screenshots", "time": "time"}
WRAP_UP_NAMES = {"tool_calls": "tool call", "screenshots": "screenshot", "time": "time"}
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


LOG_OUT = re.compile(r"\b(?:log|sign)\w*[ -]?out\b", re.IGNORECASE)
NO_LOG_OUT = ("A run never logs out: it signs in with the saved `sf` CLI login, without a password or 2FA code, so after a "
              "log out it could not sign in again.")


def literal(text: str) -> str:
    """The agent's own text in a table cell, shown as written: no character of it can end the cell or the row."""
    flat = " ".join(text.split())
    for char, entity in (("&", "&amp;"), ("<", "&lt;"), ("\\", "&#92;"), ("|", "&#124;")):
        flat = flat.replace(char, entity)
    return flat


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
    """A run with two passes: the language of each, what was cleaned before it, and the restore. The restore row
    also when no pass was completed: a start can switch the language and fail before its first pass."""
    if not run.get("passes") and run.get("language_original") is None:
        return []
    rows = [(f"Pass {p['pass']}", f"{code(p['pass_lang'])}{_locale(p)} · {_count(len(p['checkpoints']), 'checkpoint')} · "
                                  f"{_cleanup(p)} before it")
            for p in run.get("passes") or []]
    restored = run.get("language_restored")
    state = {True: "restored", False: "NOT restored: set it back by hand", None: "not restored yet"}[restored]
    return [*rows, ("User's language", f"{code(run.get('language_original'))} · {state}")]


def _status(run: dict[str, Any]) -> str:
    """A wrap-up or a skipped step does not change run.status, but the reader sees it in the first lines. "Told to":
    the server only knows that it sent the message. No number of steps: the agent may put several in one entry."""
    status = STATUS_TEXT.get(run["status"], run["status"])
    wrap_up = run["budget_used"].get("wrap_up")  # absent before 4.2.0
    if wrap_up and run["status"] == "completed":
        status += f" · told to wrap up near the {WRAP_UP_NAMES[wrap_up['limit']]} limit, coverage may be incomplete"
    return f"{status} · some use case steps not done (see below)" if run.get("skipped_steps") else status


def _limit_note(used: dict[str, Any]) -> str:
    """The limit the run reached or, if none, when the agent was told to wrap up."""
    if used["exhausted"]:
        return f" · limit reached: {LIMIT_NAMES.get(used['exhausted'], used['exhausted'])}"
    wrap_up = used.get("wrap_up")
    return f" · told to wrap up at call {wrap_up['tool_call']} ({wrap_up['minutes']:g} min)" if wrap_up else ""


def _agent_table(run: dict[str, Any], title: str, heads: tuple[str, str], items: list[dict[str, Any]], row) -> list[str]:
    """A list the agent gave finish: one row per item, with its passes in a run that has them."""
    columns = [heads[0], *(["Pass"] if run.get("passes") else []), heads[1]]
    lines = [f"### {title}", "", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for item in items:
        first, last = row(item)
        passes = [", ".join(str(n) for n in sorted(item["passes"]))] if run.get("passes") else []
        lines.append("| " + " | ".join((literal(first), *passes, literal(last))) + " |")
    return ["", *lines]


def _agent_lists(run: dict[str, Any]) -> list[str]:
    """The use case steps not done and the rows deleted. An empty list shows nothing; a list the agent did not
    give (no finish, or not a valid one) says so, because it does not mean there were none."""
    skipped, deleted = run.get("skipped_steps"), run.get("deleted_rows")
    lines: list[str] = []
    if skipped:
        lines += _agent_table(run, "Use case steps not done", ("Step", "Reason"), skipped,
                              lambda s: (s["step"], s["reason"]))
        if any(LOG_OUT.search(f"{s['step']} {s['reason']}") for s in skipped):  # the agent only names its rule
            lines += ["", NO_LOG_OUT]
    elif skipped is None and run.get("usecase"):
        lines += ["", "**Use case steps not done:** not reported by the agent."]
    if deleted:
        lines += _agent_table(run, "Rows the agent deleted", ("Row", "Saved before"), deleted,
                              lambda d: (d["row"], "yes" if d["saved"] else "no"))
    elif deleted is None:
        lines += ["", "**Rows the agent deleted:** not reported by the agent."]
    return lines


def _metadata(run: dict[str, Any], count: int) -> list[str]:
    used, lim = run["budget_used"], run["limits"]
    rows = [
        ("Org", code(urlsplit(run["base_url"]).netloc)),
        *([("Use case", f"{run['usecase']['id']}: {run['usecase']['title']}")] if run.get("usecase") else []),
        ("Status", _status(run)),
        ("Started", _when(run["started_at"])),
        ("Finished", _when(run["finished_at"])),
        ("Duration", _duration(run["duration_s"])),
        ("Budget used", f"{used['tool_calls']}/{lim['max_tool_calls']} tool calls · "
                        f"{used['screenshots']}/{lim['max_screenshots']} screenshots · "
                        f"{used['minutes']:g}/{lim['max_minutes']:g} min{_limit_note(used)}"),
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
        f"- **Element:** {code(f['element'])}",
        f"- **EN text:** {code(f['en_text'])}",
        f"- **{label} text:** {code(f['target_text'])}",
        f"- **Suggested fix:** {code(f['suggested_fix'])}",
        f"- **Evidence:** {_evidence(f['evidence'])}",
    ]


def _checkpoints(data: dict[int, dict[str, Any]], run: dict[str, Any]) -> list[str]:
    """One row per checkpoint name, a mark in each pass that has it: a name in one pass only is flagged."""
    numbers = list(data)
    names = list(dict.fromkeys(n for d in data.values() for n in d["checkpoints"]))
    if not names:
        return ["No checkpoints were saved."]
    heads = [f"Pass {n} ({code(_pass_lang(run, n))})" if _pass_lang(run, n) else f"Pass {n}" for n in numbers]
    lines = ["| Checkpoint | " + " | ".join(heads) + " | Note |", "|---|" + "---|" * len(numbers) + "---|"]
    for name in names:
        have = [n for n in numbers if name in data[n]["checkpoints"]]
        marks = " | ".join("✓" if n in have else "—" for n in numbers)
        only = f"only in pass {have[0]}" if len(numbers) > 1 and len(have) == 1 else ""
        lines.append(f"| {code(name)} | {marks} | {only} |")
    return lines


def _pass_lang(run: dict[str, Any], number: int) -> str | None:
    return next((p["pass_lang"] for p in run.get("passes") or [] if p["pass"] == number), None)


def _sequence(data: dict[int, dict[str, Any]], key: str, render_item) -> list[str]:
    """What each pass saw, in the order it saw it: row n holds the n-th item of every pass, so the same step of
    the use case in two languages stands on one row (an empty cell: that pass saw fewer)."""
    numbers = list(data)
    columns = [[render_item(k, n) for k, n in data[number][key].items()] for number in numbers]
    if not any(columns):
        return ["None."]
    lines = ["| # | " + " | ".join(f"Pass {n}" if n else "Run" for n in numbers) + " |",
             "|--:|" + "---|" * len(numbers)]
    for i in range(max(len(c) for c in columns)):
        lines.append(f"| {i + 1} | " + " | ".join(cell(c[i]) if i < len(c) else "" for c in columns) + " |")
    return lines


def _calls(data: dict[int, dict[str, Any]], run: dict[str, Any]) -> list[str]:
    """One row per tool in the server's order, a column per pass; an empty cell is 0; the last row is the total."""
    numbers = list(data)
    used = {tool for d in data.values() for tool in d["calls"]}
    tools = [*(t for t in TOOL_ORDER if t in used), *sorted(used - set(TOOL_ORDER))]
    heads = [f"Pass {n}" if n else "Run" for n in numbers]
    lines = ["| Tool | " + " | ".join(heads) + " |", "|---|" + "---:|" * len(numbers)]
    for tool in tools:
        lines.append(f"| {code(tool)} | " + " | ".join(str(data[n]["calls"].get(tool) or "") for n in numbers) + " |")
    totals = " | ".join(f"**{sum(data[n]['calls'].values())}**" for n in numbers)
    return [*lines, f"| **Total** | {totals} |"]


def _coverage(coverage: dict[str, Any], run: dict[str, Any]) -> list[str]:
    data = coverage.get("passes") or {}
    lines = ["Taken from the trajectory: what the agent did in each pass. There is no map of the application, so "
             "states the agent did not reach are not listed."]
    if not data:
        return [*lines, "", "No calls were recorded."]
    lines += ["", "### Checkpoints", "", *_checkpoints(data, run)]
    lines += ["", "### Dialogs seen", "", *_sequence(data, "dialogs", lambda k, n: code(k) + (f" ×{n}" if n > 1 else ""))]
    lines += ["", "### Toasts", "", *_sequence(data, "toasts",
                                              lambda k, n: f"{k[0]}: {code(k[1])}" + (f" ×{n}" if n > 1 else ""))]
    lines += ["", "### Calls", "", *_calls(data, run)]
    blocked = coverage.get("blocked_navigations") or []
    if blocked:
        lines += ["", f"Navigations to other sites that were blocked: {len(blocked)} "
                      f"({', '.join(code(u) for u in blocked[:10])}{', …' if len(blocked) > 10 else ''})"]
    return lines


def _title(run: dict[str, Any]) -> str:
    """The use case and the target language: `UC-01 · French (fr:fr_CA)`."""
    parts = [run["usecase"]["id"]] if run.get("usecase") else ["i18n-explorer report"]
    target = run.get("target")
    if target:
        parts.append(f"{target_name(run)} ({target['language']}:{target['locale']})")
    return " · ".join(parts)


def render(document: dict[str, Any], coverage: dict[str, Any]) -> str:
    run, findings = document["run"], document["findings"]
    lines = [f"# {_title(run)}", "", REVIEW_NOTE.format(target=target_name(run)), ""]
    if run.get("preset") in PRESET_NOTES:
        lines += [PRESET_NOTES[run["preset"]].format(preset=run["preset"]), ""]
    lines += ["## Run", "", *_metadata(run, len(findings)), *_agent_lists(run)]
    if run.get("finish_summary"):
        lines += ["", "**Agent's summary:** " + run["finish_summary"].strip()]
    lines += ["", "## Summary", "", *_summary_table(findings)]
    if findings:
        lines += ["", "## Findings"]
        for f in findings:
            lines += ["", *_finding(f, run)]
    lines += ["", "## Coverage", "", *_coverage(coverage, run), ""]
    return "\n".join(lines)
