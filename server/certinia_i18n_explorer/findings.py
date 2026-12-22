"""report_finding: validation against the findings schema, and the findings file.

A report is validated against the finding definition minus the fields the server
adds (id, evidence). Every field-level error is returned at once, so the agent can
correct all of them in one retry. A valid report is recorded as given, except that an
element written in read_page's testid notation is reduced to the bare testid.
"""

import copy
import json
import os
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:  # imported when a run starts: the server answers Claude Code before it loads jsonschema
    import jsonschema

SCHEMA_FILE = Path(__file__).parent / "schema" / "findings.schema.json"
SCHEMA_VERSION = "4.3.0"
SERVER_FIELDS = ("id", "evidence", "pass", "pass_lang", "checkpoint_pass")
AGENT_FIELDS = ("category", "severity", "locale", "element", "target_text", "en_text",
                "suggested_fix", "description")
OPTIONAL_FIELDS = ("checkpoint",)  # an agent field a run without passes does not have
FINISH_LISTS = ("skipped_steps", "deleted_rows")  # what finish takes besides the summary


# read_page shows a testid as `[testid=X]` after the role (`img [testid=X]`), and action
# results say `testid=X`. Agents sometimes copy either where the schema asks for X itself.
ELEMENT_TESTID = re.compile(r"\s*(?:[a-z]+\s+)?\[testid=([^\s\[\]]+)\]\s*|\s*testid=([^\s\[\]]+)\s*")


@cache
def load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def _validator(schema: dict[str, Any]) -> jsonschema.Draft202012Validator:
    import jsonschema

    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())


def report_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The finding definition as the agent reports it: without the server's fields."""
    finding = copy.deepcopy(schema["$defs"]["finding"])
    for name in SERVER_FIELDS:
        finding["properties"].pop(name)
        if name in finding["required"]:
            finding["required"].remove(name)
    return {"$schema": schema["$schema"], **finding}


def field_errors(validator: jsonschema.Draft202012Validator, report: Any) -> list[str]:
    """Every validation error, one line per field, in field order."""
    messages: list[str] = []
    for err in sorted(validator.iter_errors(report), key=lambda e: [str(p) for p in e.absolute_path]):
        where = ".".join(str(p) for p in err.absolute_path)
        if "then" in err.schema_path and err.validator == "type" and isinstance(report, dict):
            text = f"{where}: required when locale is {report.get('locale')!r}, got {err.instance!r}"
        elif err.validator == "additionalProperties":
            text = f"{err.message}; allowed fields: {', '.join((*AGENT_FIELDS, *OPTIONAL_FIELDS))}"
        else:
            text = f"{where}: {err.message}" if where else err.message
        if text not in messages:
            messages.append(text)
    return messages


def finish_schemas(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The schemas of the lists the agent gives finish, as findings.json holds them."""
    return {name: schema["$defs"]["run"]["properties"][name] for name in FINISH_LISTS}


def finish_lists(args: dict[str, Any], schema: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """(the valid lists, name -> what is wrong with a missing or malformed one). Nothing is raised: finish ends the
    run whatever it was given, and the report says which list the agent did not report. The message names the field
    and the rule it breaks, never the value: a cut value could hold the part of a token that redaction cannot see."""
    valid, wrong = {}, {}
    for name, definition in finish_schemas(schema).items():
        if name not in args:
            wrong[name] = "missing"
        elif error := next(_validator(definition).iter_errors(args[name]), None):
            wrong[name] = f"{error.json_path}: {error.validator} {error.validator_value}"
        else:
            valid[name] = args[name]
    return valid, wrong


def normalize_element(element: str | None) -> str | None:
    """The bare testid for `[testid=X]`, `testid=X` or `<role> [testid=X]`; anything else unchanged."""
    if element is None or element.count("testid=") != 1:
        return element
    match = ELEMENT_TESTID.fullmatch(element)
    return (match.group(1) or match.group(2)) if match else element


@dataclass
class FindingStore:
    schema: dict[str, Any]
    messages: Any  # texts.Texts
    # (seq, the pass to take it from or None, checkpoint or None) -> evidence paths
    evidence_for: Callable[[int, int | None, str | None], list[str]]
    # A run with two passes: {"pass": n, "pass_lang": "de:de_DE", "checkpoints": [names of this pass],
    # "english_checkpoints": [names of pass 1, the English pass]}
    pass_context: Callable[[], dict[str, Any] | None] = lambda: None
    findings: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._validator = _validator(report_schema(self.schema))

    def report(self, args: dict[str, Any], seq: int) -> str:
        errors = field_errors(self._validator, args)
        if errors:
            message = "; ".join(errors)
            self.events.append({"seq": seq, "event": "invalid", "message": message})
            return self.messages.msg("invalid", message=message)
        context = self.pass_context()
        checkpoint = args.get("checkpoint")
        # the English version of a state is in pass 1: a finding about it (locale en) may be reported in
        # pass 2 and names its pass 1 checkpoint; any other finding names a checkpoint of its own pass
        english = context is not None and args["locale"] == "en"
        evidence_pass = 1 if english else (context["pass"] if context else None)
        names = (context["english_checkpoints"] if english else context["checkpoints"]) if context else []
        if checkpoint is not None and checkpoint not in names:
            known = ", ".join(names) or "none"
            where = ("pass 1 (a finding with locale en names a checkpoint of the English pass)"
                     if english and context["pass"] != 1 else "this pass")
            message = f"checkpoint: {checkpoint!r} is not a checkpoint of {where} (checkpoints: {known})"
            self.events.append({"seq": seq, "event": "invalid", "message": message})
            return self.messages.msg("invalid", message=message)
        finding = {"id": f"F{len(self.findings) + 1:03d}"}
        finding.update({k: args[k] for k in AGENT_FIELDS})
        if context is not None:
            finding.update({"pass": context["pass"], "pass_lang": context["pass_lang"], "checkpoint": checkpoint,
                            "checkpoint_pass": evidence_pass if checkpoint is not None else None})
        finding["element"] = normalize_element(finding["element"])
        finding["evidence"] = self.evidence_for(seq, evidence_pass, checkpoint)
        self.findings.append(finding)
        self.events.append({"seq": seq, "event": "recorded", "id": finding["id"]})
        return self.messages.msg("recorded", n=len(self.findings))


def validate_document(document: dict[str, Any], schema: dict[str, Any]) -> None:
    _validator(schema).validate(document)


def write_json(path: Path, document: dict[str, Any]) -> None:
    """Write through a temporary file, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)
