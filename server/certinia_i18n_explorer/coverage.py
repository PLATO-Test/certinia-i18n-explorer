"""Coverage, taken from the trajectory alone: what the agent did in each pass of a Salesforce run.

Per pass: the checkpoints (the states compared), the dialogs seen by their title, the toasts Salesforce
raised (what Save, Submit and Delete answered) and how many calls of each tool were made. Timesheet Entry is
a single-page app, so pages and form posts say nothing here. There is no map of the app: this lists what was
reached, not what was missed.
"""

from collections import Counter
from typing import Any, Iterable

BOOKKEEPING = ("start_run", "next_pass", "finish", "report_finding")  # not things done in the application
# Every tool the budget counts, in the order of the server's tool list (session.input_schemas; a test keeps the
# two in step): the rows of the report's calls table, so its total equals "Budget used". start_run is not in
# it: the budget does not count it.
TOOL_ORDER = ("navigate", "read_page", "screenshot", "click", "fill", "select", "press", "inspect", "page_info",
              "checkpoint", "next_pass", "report_finding", "finish")
NO_PASS = 0  # a run without --lang has no passes: its events go to one group


def primary_of(lang: str | None) -> str:
    """de_DE -> de, fr-CA -> fr, zh_CN -> zh; empty for none."""
    return (lang or "").strip().lower().replace("_", "-").split("-")[0]


def _dialog_names(event: dict[str, Any]) -> list[str]:
    """The titles of the dialogs open after the call; a dialog without a title is named by its testid or id."""
    titles = event.get("dialog_titles") or []
    names = event.get("dialogs") or []
    return [titles[i] if i < len(titles) and titles[i] else f"(untitled: {name})" for i, name in enumerate(names)]


def build(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """{"passes": {pass: {checkpoints, dialogs, toasts, calls}}, "blocked_navigations": [...]}.

    checkpoints: names in order. dialogs: title -> times it was found open after a call that changed things (a
    dialog still open on the next call counts once). toasts: (kind, message) -> count. calls: tool -> count."""
    passes: dict[int, dict[str, Any]] = {}
    blocked: list[str] = []
    open_before: dict[int, set[str]] = {}
    for event in events:
        for url in event.get("blocked_navigations") or []:
            if url not in blocked:
                blocked.append(url)
        tool = event.get("tool")
        if tool in (None, "start_run"):
            continue
        number = event.get("pass") or NO_PASS
        data = passes.setdefault(number, {"checkpoints": [], "dialogs": Counter(), "toasts": Counter(),
                                          "calls": Counter()})
        data["calls"][tool] += 1  # every call the budget counts, so the table adds up to "Budget used"
        if tool in BOOKKEEPING:
            continue
        if event.get("checkpoint") and event["checkpoint"] not in data["checkpoints"]:
            data["checkpoints"].append(event["checkpoint"])
        now = set(_dialog_names(event)) if event.get("dialog_open") else set()
        for name in now - open_before.get(number, set()):
            data["dialogs"][name] += 1
        open_before[number] = now
        for toast in event.get("toasts") or []:
            data["toasts"][(toast.get("kind") or "info", toast.get("message") or toast.get("title") or "")] += 1
    return {"passes": dict(sorted(passes.items())), "blocked_navigations": blocked}
