"""The two passes of a Salesforce run (design §1 "Run cycle"): an EN baseline, then the target language.

`Passes` is the state of one run's passes and its calls to the sf CLI (blocking; the session runs
them in a thread). It never touches the browser.

    begin()      save the user's language/locale, clear the week's Saved timecards, set en_US:en_CA   (pass 1)
    next_pass()  the same, then set the target language                                         (pass 2)
    restore()    put the saved language/locale back; safe to call again

The cleanup is a write, and every check comes before the first one: the week's timecards are scanned,
the approver and the workitems are read, and nothing is written unless every timecard is in a status
the cleanup can handle. Only `pse__Timecard_Header__c` records found by the scan, by Id, are touched: the
ones of the Contact whose `pse__Salesforce_User__c` is the role's own user, whose week contains today
(`TODAY` is the running user's today; `THIS_WEEK` would follow the locale that a pass switches).
By status: Saved and Rejected are deleted by the run role; Submitted is rejected through the approvals REST
API by the approver (the run user's `Manager`, one of the config roles), re-read, then deleted by the run
role; Approved is adjusted to Canceled in the Timesheet Entry page by the injected `adjust` (the page needs
the English baseline, so pass 1 switches before it); Canceled stays (locked for good, hidden in the page).
Any other status stops the pass. A final scan must find only Canceled ones. Timecard splits go with their
header (master-detail).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .sf_auth import Role, Runner, soql_quote
from .sf_lang import LangError, Language, LanguageSwitcher, Pair, parse_pair

BASELINE = "en_US:en_CA"  # English with the Canadian formats of the real users
TOTAL_PASSES = 2
HEADER = "pse__Timecard_Header__c"
SAVED, SUBMITTED, APPROVED, REJECTED, CANCELED = "Saved", "Submitted", "Approved", "Rejected", "Canceled"
STATUSES = (SAVED, SUBMITTED, APPROVED, REJECTED, CANCELED)
REJECT_PATH = "/services/data/v68.0/process/approvals/"
Adjust = Callable[[list[str]], list[str]]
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
    deleted: list[str] = field(default_factory=list)   # every Id deleted (Saved, Rejected, and the rejected Submitted)
    rejected: list[str] = field(default_factory=list)  # Submitted ones rejected by the approver (also in deleted)
    adjusted: list[str] = field(default_factory=list)  # Approved ones adjusted to Canceled
    canceled: list[str] = field(default_factory=list)  # Canceled ones found and left alone
    checkpoints: dict[str, Checkpoint] = field(default_factory=dict)
    browser_locale: str | None = None  # the browser's locale (= its Accept-Language) in this pass; set by the session

    def done(self) -> str:
        parts = [f"{name} {', '.join(ids)}" for name, ids in
                 (("deleted", self.deleted), ("rejected", self.rejected), ("adjusted", self.adjusted)) if ids]
        return "; ".join(parts)

    def as_dict(self) -> dict:
        return {"pass": self.number, "pass_lang": str(self.pair), "deleted_timecards": list(self.deleted),
                "rejected_timecards": list(self.rejected), "adjusted_timecards": list(self.adjusted),
                "canceled_timecards": list(self.canceled), "checkpoints": list(self.checkpoints),
                **({"browser_locale": self.browser_locale} if self.browser_locale else {})}


def browser_locale(pair: Pair, baseline: Pair | None = None) -> str:
    """The browser locale (BCP 47) of a pass: en-US for the baseline, else the pair's locale (de_DE -> de-DE,
    zh_CN -> zh-CN, fr_CA -> fr-CA)."""
    if pair == (baseline or parse_pair(BASELINE, {})):
        return "en-US"
    return pair.locale.replace("_", "-")


def lang_matches(pair: Pair, html_lang: str | None) -> bool:
    """Does <html lang> show the pair's language? Lightning gives `en-US` for en_US and `fr` for fr."""
    primary = lambda s: re.split(r"[-_]", (s or "").strip().lower())[0]  # noqa: E731
    return bool(html_lang) and primary(html_lang) == primary(pair.language)


class Passes:
    def __init__(self, role: Role, run: Runner, instance_url: str, target: str,
                 languages: dict[str, Language] | None = None, roles: list[Role] | tuple[Role, ...] = (),
                 adjust: Adjust | None = None):
        self.switcher = LanguageSwitcher(role, run, instance_url, languages)
        self.role = role
        self.roles = list(roles)  # the config's roles: the approver is one of them
        self.adjust = adjust  # (Approved Ids) -> Ids adjusted to Canceled, in the browser; set by the session
        self._run, self._instance_url = run, instance_url
        self._approver: tuple[LanguageSwitcher, str] | None = None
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
    def scan(self) -> list[dict]:
        """The user's timecard headers of the current week: Id, pse__Status__c, pse__Submitted__c (read
        only). Raises PassError when the user's resource Contact is not unique."""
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
                            "the timecards cannot be told apart, nothing was written")
        soql = (f"SELECT Id, pse__Status__c, pse__Submitted__c FROM {HEADER} "
                f"WHERE pse__Resource__c = '{soql_quote(contacts[0]['Id'])}' "
                "AND pse__Start_Date__c <= TODAY AND pse__End_Date__c >= TODAY")
        rows = self._sf(["data", "query", "--query", soql]).get("records") or []
        for row in rows:
            if not SF_ID.fullmatch(str(row.get("Id"))):
                raise PassError(f"the scan returned {row.get('Id')!r}, which is not a record Id; nothing was written")
        return rows

    def _by_status(self, rows: list[dict]) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {s: [] for s in STATUSES}
        unknown = []
        for row in rows:
            status = row.get("pse__Status__c")
            if status in groups:
                groups[status].append(row["Id"])
            else:
                unknown.append(f"{row['Id']} ({status})")
        if unknown:
            raise PassError(f"the current week of {self.role.name} holds timecards in a status the cleanup does "
                            f"not handle: {', '.join(unknown)}. They are not touched; nothing was written. Remove "
                            "or move them by hand, or run in another week, then start again")
        return groups

    def _delete(self, ids: list[str], record: PassRecord) -> None:
        for record_id in ids:
            if not SF_ID.fullmatch(record_id):
                raise PassError(f"refusing to delete {record_id!r}: not a record Id")
            self._sf(["data", "delete", "record", "--sobject", HEADER, "--record-id", record_id])
            record.deleted.append(record_id)

    def _approver_for(self) -> tuple[LanguageSwitcher, str]:
        """The run user's Manager as a config role: its switcher (used for sf calls and its own-user check
        only) and the user's Id. Raises PassError when there is none or the alias is another user."""
        if self._approver is not None:
            return self._approver
        user_id = self.switcher.user_id
        rows = self._sf(["data", "query", "--query",
                         f"SELECT ManagerId, Manager.Username FROM User WHERE Id = '{soql_quote(user_id)}'"]
                        ).get("records") or []
        manager_id = (rows[0].get("ManagerId") if rows else None) or ""
        username = ((rows[0].get("Manager") or {}).get("Username") if rows else None) or ""
        if not username:
            raise PassError(f"{self.role.name} has no Manager in the org, so a Submitted timecard cannot be "
                            "rejected; nothing was written")
        role = next((r for r in self.roles if r.username.lower() == username.lower()), None)
        if role is None:
            raise PassError(f"the Manager of {self.role.name} is {username}, which is not a role of the run "
                            "config (the approver of a Submitted timecard); nothing was written")
        switcher = LanguageSwitcher(role, self._run, self._instance_url, self.switcher.languages)
        try:
            actual = switcher._resolve_user()  # refuses an alias that is not the configured user
        except LangError as exc:
            raise PassError(f"{exc}; nothing was written") from None
        if actual != manager_id:
            raise PassError(f"role {role.name} ({username}) is not the Manager of {self.role.name}; "
                            "nothing was written")
        self._approver = (switcher, actual)
        return self._approver

    def _workitems(self, submitted: list[str], approver_id: str) -> dict[str, str]:
        """Submitted header Id -> its Pending workitem Id, for the approver. PassError otherwise."""
        quoted = ", ".join(f"'{soql_quote(i)}'" for i in submitted)
        rows = self._sf(["data", "query", "--query",
                         "SELECT Id, ActorId, ProcessInstance.Status, ProcessInstance.TargetObjectId "
                         f"FROM ProcessInstanceWorkitem WHERE ProcessInstance.TargetObjectId IN ({quoted})"]
                        ).get("records") or []
        found: dict[str, list[dict]] = {i: [] for i in submitted}
        for row in rows:
            target = (row.get("ProcessInstance") or {}).get("TargetObjectId")
            if target in found:
                found[target].append(row)
        items = {}
        for record_id, work in found.items():
            if len(work) != 1:
                raise PassError(f"Submitted timecard {record_id} has {len(work)} approval workitems, expected one; "
                                "nothing was written")
            status = (work[0].get("ProcessInstance") or {}).get("Status")
            if status != "Pending" or work[0].get("ActorId") != approver_id:
                raise PassError(f"the approval of Submitted timecard {record_id} is {status} for actor "
                                f"{work[0].get('ActorId')}, not Pending for the Manager; nothing was written")
            if not SF_ID.fullmatch(str(work[0].get("Id"))):
                raise PassError(f"workitem {work[0].get('Id')!r} is not a record Id; nothing was written")
            items[record_id] = work[0]["Id"]
        return items

    def _reject(self, switcher: LanguageSwitcher, workitem: str, comment: str) -> None:
        body = {"requests": [{"actionType": "Reject", "contextId": workitem, "comments": comment}]}
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        path = Path(handle.name)
        try:
            with handle:
                json.dump(body, handle)
            try:
                result = switcher.sf(["api", "request", "rest", REJECT_PATH, "--method", "POST",
                                      "--body", f"@{path}"])
            except LangError as exc:
                raise PassError(str(exc)) from None
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        status, answer = result.get("statusCode"), result.get("body")  # never the headers
        entry = answer[0] if isinstance(answer, list) and answer else {}
        if not (isinstance(status, int) and 200 <= status < 300 and isinstance(entry, dict)
                and entry.get("success") is True and entry.get("instanceStatus") == "Rejected"):
            raise PassError(f"the approver's Reject of workitem {workitem} was not accepted "
                            f"(HTTP {status}, instanceStatus {entry.get('instanceStatus') if isinstance(entry, dict) else None})")

    def _statuses(self, ids: list[str]) -> dict[str, dict]:
        """Re-read: Id -> row, through the scan's own query (the scope stays the Contact and the week)."""
        return {r["Id"]: r for r in self.scan() if r["Id"] in ids}

    def _prepare(self, record: PassRecord) -> list[str]:
        """Every check, then the API writes (delete Saved and Rejected, reject and delete Submitted).
        Returns the Approved Ids, which the browser adjusts."""
        groups = self._by_status(self.scan())
        approver = items = None
        if groups[SUBMITTED]:
            approver = self._approver_for()
            items = self._workitems(groups[SUBMITTED], approver[1])
        if groups[APPROVED] and self.adjust is None:
            raise PassError("the week holds Approved timecards, which are adjusted to Canceled in the browser, "
                            f"but this run has no browser to do it: {', '.join(groups[APPROVED])}; nothing was written")
        record.canceled.extend(groups[CANCELED])
        self._delete(groups[SAVED] + groups[REJECTED], record)
        for record_id in groups[SUBMITTED]:
            self._reject(approver[0], items[record_id], f"i18n explorer cleanup before pass {record.number}")
            row = self._statuses([record_id]).get(record_id)
            if row is None or row.get("pse__Status__c") != REJECTED or row.get("pse__Submitted__c"):
                raise PassError(f"timecard {record_id} is not Rejected after the approver's Reject; it is not deleted")
            record.rejected.append(record_id)
            self._delete([record_id], record)
        return groups[APPROVED]

    def _adjust(self, ids: list[str], record: PassRecord) -> None:
        try:
            adjusted = self.adjust(list(ids))
        except PassError:
            raise
        except Exception as exc:
            raise PassError(f"adjusting the Approved timecards in the browser failed: {exc}") from None
        record.adjusted.extend(adjusted)
        if sorted(adjusted) != sorted(ids):
            raise PassError(f"the browser adjusted {', '.join(adjusted) or 'nothing'}, the scan found {', '.join(ids)}")
        rows = self._statuses(ids)
        bad = [f"{i} ({rows.get(i, {}).get('pse__Status__c', 'gone')})" for i in ids
               if rows.get(i, {}).get("pse__Status__c") != CANCELED]
        if bad:
            raise PassError(f"after the adjustment these timecards are not Canceled: {', '.join(bad)}")

    def _confirm(self) -> None:
        """The final scan: only Canceled timecards may be left."""
        left = [f"{r['Id']} ({r.get('pse__Status__c')})" for r in self.scan() if r.get("pse__Status__c") != CANCELED]
        if left:
            raise PassError(f"after the cleanup the week still holds: {', '.join(left)}")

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
        record = PassRecord(len(self.records) + 1, pair)
        switched = False
        try:
            approved = self._prepare(record)
            if approved:
                if pair == self.baseline:  # the Timesheet Entry labels the routine looks for are English
                    self._switch(pair)
                    switched = True
                self._adjust(approved, record)
            self._confirm()
            if not switched:
                self._switch(pair)
        except PassError as exc:
            done = record.done()
            raise PassError(f"{exc} (done before the failure: {done})" if done else str(exc)) from None
        self.records.append(record)
        return record

    def _switch(self, pair: Pair) -> None:
        try:
            self.switcher.switch(str(pair))
        except LangError as exc:
            raise PassError(str(exc)) from None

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
        language = self.switcher.languages.get(self.target.language)
        target = {"language": self.target.language, "locale": self.target.locale,
                  "name": (language.name if language else "") or self.target.language}
        return {"target": target,
                "language_original": str(self.original) if self.original else None,
                "language_restored": self.restored,
                "passes": [r.as_dict() for r in self.records]}
