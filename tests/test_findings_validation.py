"""findings.py: report_finding's checks, and the documents the findings schema takes and refuses."""

import json
from pathlib import Path

import jsonschema
import pytest

from certinia_i18n_explorer.findings import (AGENT_FIELDS, FINISH_LISTS, FindingStore, load_schema, normalize_element,
                                             validate_document)
from certinia_i18n_explorer.options import PRESETS
from certinia_i18n_explorer.session import input_schemas
from certinia_i18n_explorer.texts import load_texts

VALID = {
    "category": "missing_translation",
    "severity": "medium",
    "locale": "target",
    "element": "submit-button",
    "target_text": "Submit",
    "en_text": "Submit",
    "suggested_fix": "Envoyer",
    "description": "The submit button is not translated.",
}


@pytest.fixture
def store():
    return FindingStore(load_schema(), load_texts(), lambda seq, in_pass, checkpoint: [f"trajectory.jsonl#seq={seq}"])


def test_a_valid_report_is_recorded_with_id_and_evidence(store):
    assert store.report(dict(VALID), seq=7) == "recorded (finding 1)"
    assert store.report(dict(VALID, target_text="Cancel"), seq=9) == "recorded (finding 2)"
    first, second = store.findings
    assert first["id"] == "F001" and second["id"] == "F002"
    assert first["evidence"] == ["trajectory.jsonl#seq=7"]
    assert list(first) == ["id", *AGENT_FIELDS, "evidence"]


def test_every_field_error_is_returned_at_once(store):
    reply = store.report({"category": "typo", "severity": "urgent", "locale": "target",
                          "target_text": None, "description": ""}, seq=3)
    assert reply.startswith("invalid: ")
    assert reply.endswith("Correct the fields and call report_finding again.")
    for part in ("'element' is a required property",
                 "category: 'typo' is not one of", "severity: 'urgent' is not one of",
                 "description: '' should be non-empty",
                 "target_text: required when locale is 'target', got None"):
        assert part in reply
    assert store.findings == []
    assert store.events[-1]["event"] == "invalid"


def test_the_text_of_the_affected_locale_is_required(store):
    reply = store.report(dict(VALID, locale="en", en_text=None), seq=1)
    assert "en_text: required when locale is 'en', got None" in reply
    assert store.report(dict(VALID, target_text=None, locale="en"), seq=2) == "recorded (finding 1)"


def test_the_page_urls_are_no_longer_fields(store):
    reply = store.report(dict(VALID, target_url="https://site.example/fr", en_url=None), seq=1)
    assert "Additional properties are not allowed" in reply and "target_url" in reply and "en_url" in reply


def test_unknown_and_server_fields_are_rejected(store):
    reply = store.report(dict(VALID, id="F999", page_path="/fr/"), seq=1)
    assert "Additional properties are not allowed" in reply
    assert "allowed fields: category, severity" in reply
    assert store.findings == []


@pytest.mark.parametrize("given, recorded", [
    ("[testid=site-footer]", "site-footer"),
    ("testid=site-footer", "site-footer"),
    ("img [testid=landing-banner-image]", "landing-banner-image"),
    ("site-footer", "site-footer"),
    ('button "Envoyer"', 'button "Envoyer"'),
    ('heading "Not Found"', 'heading "Not Found"'),
    ("[testid=a] / [testid=b]", "[testid=a] / [testid=b]"),
    ("testid=a testid=b", "testid=a testid=b"),
    ("apply-email-label / apply-error-email", "apply-email-label / apply-error-email"),
    (None, None),
])
def test_element_in_testid_notation_is_reduced_to_the_testid(given, recorded):
    assert normalize_element(given) == recorded


def test_a_recorded_finding_has_the_bare_testid(store):
    store.report(dict(VALID, element="img [testid=landing-banner-image]"), seq=4)
    assert store.findings[0]["element"] == "landing-banner-image"


def fixture_document():
    return json.loads((Path(__file__).parent / "fixtures" / "findings.json").read_text(encoding="utf-8"))


def test_the_fixture_document_is_valid():
    document = fixture_document()
    validate_document(document, load_schema())


def test_every_preset_is_a_valid_preset():
    document = fixture_document()
    for preset in PRESETS:
        document["run"]["preset"] = preset
        validate_document(document, load_schema())
    document["run"]["preset"] = "quick"  # still in the enum; runs since 0.22.0 do not write it
    validate_document(document, load_schema())
    document["run"]["preset"] = "opus-high"
    with pytest.raises(jsonschema.ValidationError):
        validate_document(document, load_schema())


BROWSER = {
    "name": "chromium",
    "version": "141.0.7390.37",
    "playwright_version": "1.56.0",
    "mode": "headed",
    "viewport": {"width": 1920, "height": 1080},
}


def _document_with(browser):
    document = fixture_document()
    document["run"]["browser"] = browser
    return document


def test_a_document_with_a_browser_is_valid():
    validate_document(_document_with(BROWSER), load_schema())


def test_a_document_without_a_browser_or_with_null_is_valid():
    document = _document_with(None)
    validate_document(document, load_schema())
    del document["run"]["browser"]
    validate_document(document, load_schema())


@pytest.mark.parametrize("change", [
    {"mode": "window"},
    {"name": "firefox"},
    {"version": ""},
    {"viewport": {"width": 0, "height": 1080}},
    {"viewport": {"width": 1920}},
    {"viewport": {"width": 1920, "height": 1080, "scale": 1}},
    {"extra": True},
])
def test_an_invalid_browser_is_rejected(change):
    with pytest.raises(jsonschema.ValidationError):
        validate_document(_document_with(dict(BROWSER, **change)), load_schema())


def test_the_lists_of_finish_are_optional_in_a_document_and_required_by_the_tool():
    document = _document_with(None)
    for name in FINISH_LISTS:
        del document["run"][name]
    validate_document(document, load_schema())
    finish = input_schemas(load_schema())["finish"]
    assert finish["required"] == ["summary", *FINISH_LISTS] == list(finish["properties"])


def test_the_fixture_and_schema_id_have_the_current_version():
    document = _document_with(None)
    assert document["run"]["schema_version"] == "4.3.0"
    assert load_schema()["$id"] == "urn:i18n-explorer:findings:4.3.0"


WRAP_UP = {"limit": "time", "tool_call": 65, "minutes": 22.72}


def test_the_wrap_up_is_optional_and_its_fields_are_checked():
    document = _document_with(None)
    used = document["run"]["budget_used"]
    for value in (WRAP_UP, None):
        used["wrap_up"] = value
        validate_document(document, load_schema())
    for wrong in ({**WRAP_UP, "limit": "tokens"}, {**WRAP_UP, "extra": 1}, {"limit": "time"}):
        used["wrap_up"] = wrong
        with pytest.raises(jsonschema.ValidationError):
            validate_document(document, load_schema())
    del used["wrap_up"]
    validate_document(document, load_schema())
