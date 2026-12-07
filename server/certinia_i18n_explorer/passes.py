"""The two passes of a Salesforce run (design §1 "Run cycle"): an EN baseline, then the target language.

`Passes` is the state of one run's passes and its calls to the sf CLI (blocking; the session runs
them in a thread). It never touches the browser.

    begin()      save the user's language/locale, clear the week's Saved timecards, set en_US:en_CA   (pass 1)
    next_pass()  the same, then set the target language                                         (pass 2)
    restore()    put the saved language/locale back; safe to call again

The cleanup is a write. It is scanned first and nothing is deleted unless every timecard of the
user's current week is Saved. Only `pse__Timecard_Header__c` records found by the scan, by Id, are
deleted: the ones of the Contact whose `pse__Salesforce_User__c` is the role's own user, whose week
contains today (`TODAY` is the running user's today; `THIS_WEEK` would follow the locale that a
pass switches) and whose status is Saved. Timecard splits go with their header (master-detail).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .sf_auth import Role, Runner, soql_quote
from .sf_lang import LangError, Language, LanguageSwitcher, Pair, parse_pair

BASELINE = "en_US:en_CA"  # English with the Canadian formats of the real users
TOTAL_PASSES = 2
HEADER = "pse__Timecard_Header__c"
SAVED = "Saved"
CHECKPOINT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,59}")
SF_ID = re.compile(r"[A-Za-z0-9]{15,18}")


class PassError(Exception):
    """A pass cannot start or continue. Worded for the agent and the user; holds no token or URL."""


@dataclass
class Checkpoint:
    name: str
    url: str
    text: str
    screenshot: str | None = None  # relative to the run folder


@dataclass
class PassRecord:
    number: int
    pair: Pair
    deleted: list[str] = field(default_factory=list)
    checkpoints: dict[str, Checkpoint] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"pass": self.number, "pass_lang": str(self.pair), "deleted_timecards": list(self.deleted),
                "checkpoints": list(self.checkpoints)}


def lang_matches(pair: Pair, html_lang: str | None) -> bool:
    """Does <html lang> show the pair's language? Lightning gives `en-US` for en_US and `fr` for fr."""
    primary = lambda s: re.split(r"[-_]", (s or "").strip().lower())[0]  # noqa: E731
    return bool(html_lang) and primary(html_lang) == primary(pair.language)


class Passes:
    def __init__(self, role: Role, run: Runner, instance_url: str, target: str,
                 languages: dict[str, Language] | None = None):
        self.switcher = LanguageSwitcher(role, run, instance_url, languages)
        self.role = role
        self.baseline = parse_pair(BASELINE, self.switcher.languages)
        self.target = parse_pair(target, self.switcher.languages)
        self.records: list[PassRecord] = []
        self.restored: bool | None = None  # None: nothing to restore yet; False: it failed
        self.restore_error: str | None = None

    # -- state ------------------------------------------------------------------
    @property
    def current(self) -> PassRecord | None:
        return self.records[-1] if self.records else None

    @property
    def original(self) -> Pair | None:
        return self.switcher.original

    def _sf(self, args: list[str]) -> dict:
        try:
            return self.switcher.sf(args)
        except LangError as exc:
            raise PassError(str(exc)) from None

    # -- the data cleanup ---------------------------------------------------------
    def scan(self) -> list[str]:
        """Ids of the user's Saved timecards of the current week (read only). Raises PassError, and
        names what it found, when the week holds a timecard in any other status."""
        try:
            if self.switcher.user_id is None:
                self.switcher.current()  # resolves the role's own user, refuses another one
        except LangError as exc:
            raise PassError(str(exc)) from None
        user_id = self.switcher.user_id
        contacts = self._sf(["data", "query", "--query",
                             f"SELECT Id FROM Contact WHERE pse__Salesforce_User__c = '{soql_quote(user_id)}'"]
                            ).get("records") or []
        if len(contacts) != 1:
            raise PassError(f"{self.role.name}: expected one resource Contact for the user, found {len(contacts)}; "
                            "the timecards cannot be told apart, nothing was deleted")
        soql = (f"SELECT Id, pse__Status__c FROM {HEADER} WHERE pse__Resource__c = '{soql_quote(contacts[0]['Id'])}' "
                "AND pse__Start_Date__c <= TODAY AND pse__End_Date__c >= TODAY")
        rows = self._sf(["data", "query", "--query", soql]).get("records") or []
        others = [f"{r['Id']} ({r.get('pse__Status__c')})" for r in rows if r.get("pse__Status__c") != SAVED]
        if others:
            raise PassError(f"the current week of {self.role.name} holds timecards that are not Saved: "
                            f"{', '.join(others)}. They are not touched; nothing was deleted. Remove or move them "
                            "by hand, or run in another week, then start again")
        return [r["Id"] for r in rows]

    def _delete(self, ids: list[str]) -> list[str]:
        done: list[str] = []
        for record_id in ids:
            if not SF_ID.fullmatch(record_id):
                raise PassError(f"refusing to delete {record_id!r}: not a record Id")
            try:
                self._sf(["data", "delete", "record", "--sobject", HEADER, "--record-id", record_id])
            except PassError as exc:
                raise PassError(f"{exc} (deleted before the failure: {', '.join(done) or 'none'})") from None
            done.append(record_id)
        return done

    def clean(self) -> list[str]:
        """Scan, then delete what the scan found. Returns the deleted Ids."""
        return self._delete(self.scan())

    # -- the passes -----------------------------------------------------------------
    def begin(self) -> PassRecord:
        """Pass 1. Everything that can refuse comes before the first write."""
        if self.records:
            raise PassError("the run has already begun")
        try:
            self.switcher.validate(self.target)
            self.switcher.validate(self.baseline)
            self.switcher.start()  # saves the original pair
        except LangError as exc:
            raise PassError(str(exc)) from None
        return self._enter(self.baseline)

    def next_pass(self) -> PassRecord:
        if len(self.records) >= TOTAL_PASSES:
            raise PassError("next_pass was already called: the run has two passes and the second is under way")
        if not self.records:
            raise PassError("the run has not begun")
        return self._enter(self.target)

    def _enter(self, pair: Pair) -> PassRecord:
        deleted = self.clean()
        try:
            self.switcher.switch(str(pair))
        except LangError as exc:
            raise PassError(str(exc)) from None
        record = PassRecord(len(self.records) + 1, pair, deleted)
        self.records.append(record)
        return record

    def restore(self) -> str | None:
        """Put the saved language/locale back, also after an error. Never raises; the outcome is in
        `restored` and `restore_error`. Returns a sentence for the result."""
        if self.switcher.original is None:
            return "the user's language was not changed"
        if self.restored is True:
            return f"language restored to {self.switcher.original}"
        try:
            self.switcher.restore()
        except Exception as exc:
            self.restored = False
            self.restore_error = (f"could not restore {self.role.name} to {self.switcher.original}: {exc}; "
                                  "set it back by hand")
            return self.restore_error
        self.restored = True
        return f"language restored to {self.switcher.original}"

    # -- checkpoints ----------------------------------------------------------------
    def names(self, number: int) -> list[str]:
        return list(self.records[number - 1].checkpoints) if 0 < number <= len(self.records) else []

    def reference(self, name: str) -> Checkpoint | None:
        """The pass 1 snapshot of `name`, while pass 2 is under way."""
        if len(self.records) < 2:
            return None
        return self.records[0].checkpoints.get(name)

    def check_name(self, name: object) -> str:
        if not isinstance(name, str) or not CHECKPOINT_NAME.fullmatch(name):
            raise PassError("a checkpoint name is 1-60 characters: letters, digits, '.', '_' or '-', "
                            "starting with a letter or digit")
        if self.current is not None and name in self.current.checkpoints:
            raise PassError(f"checkpoint {name!r} already exists in this pass; use another name")
        return name

    def document(self) -> dict:
        return {"language_original": str(self.original) if self.original else None,
                "language_restored": self.restored,
                "passes": [r.as_dict() for r in self.records]}
