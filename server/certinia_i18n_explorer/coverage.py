"""Coverage, taken from the trajectory alone: what the agent reached in each language.

A page's language is its declared <html lang>, as recorded after every browser call.
There is no page map, so coverage lists what was reached; it cannot say what was
missed.
"""

from typing import Any, Iterable

BASELINE = "en"
UNKNOWN = "other"


def primary_of(lang: str | None) -> str:
    """de_DE -> de, fr-CA -> fr, zh_CN -> zh; empty for none."""
    return (lang or "").strip().lower().replace("_", "-").split("-")[0]


def language_of(lang: str | None, target: str | None = None) -> str:
    """The page's language as a key: en, the run's target language (its primary code, as in de), or other
    (anything else, or no lang attribute)."""
    primary = primary_of(lang)
    return primary if primary and primary in (BASELINE, primary_of(target)) else UNKNOWN


def _page(pages: dict[str, dict[str, Any]], path: str, seq: int) -> dict[str, Any]:
    return pages.setdefault(path, {"path": path, "first_seq": seq, "dialogs": [], "forms": []})


def build(events: Iterable[dict[str, Any]], target: str | None = None) -> dict[str, Any]:
    """Per language: pages reached, dialogs opened and forms submitted (with how filled).

    target is the run's target language (run.target.language), so its pages get their own group."""
    languages: dict[str, dict[str, dict[str, Any]]] = {}
    blocked: list[str] = []
    for event in events:
        seq = event.get("seq", 0)
        for url in event.get("blocked_navigations") or []:
            if url not in blocked:
                blocked.append(url)
        submit = event.get("submit")
        if submit and event.get("path_before"):
            pages = languages.setdefault(language_of(event.get("lang_before"), target), {})
            page = _page(pages, event["path_before"], seq)
            form = submit.get("form_testid") or f"form #{submit.get('form_index', 0) + 1}"
            entry = next((f for f in page["forms"] if f["form"] == form), None)
            if entry is None:
                entry = {"form": form, "submitted": []}
                page["forms"].append(entry)
            if submit.get("fill") not in entry["submitted"]:
                entry["submitted"].append(submit.get("fill"))
        path = event.get("path")
        if not path:
            continue
        pages = languages.setdefault(language_of(event.get("lang"), target), {})
        page = _page(pages, path, seq)
        if event.get("dialog_open"):
            for dialog in event.get("dialogs") or []:
                if dialog not in page["dialogs"]:
                    page["dialogs"].append(dialog)
    ordered = {lang: languages[lang] for lang in (BASELINE, primary_of(target), UNKNOWN) if lang in languages}
    return {
        "languages": {
            lang: {
                "pages": sorted(pages.values(), key=lambda p: p["first_seq"]),
                "dialogs_opened": sum(len(p["dialogs"]) for p in pages.values()),
                "forms_submitted": sum(len(f["submitted"]) for p in pages.values() for f in p["forms"]),
            }
            for lang, pages in ordered.items()
        },
        "blocked_navigations": blocked,
    }
