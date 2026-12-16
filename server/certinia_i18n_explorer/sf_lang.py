"""Switch the language and locale of a role's own User record (design §1 "Run cycle", §3).

A run uses one switcher per role:

    with LanguageSwitcher(role, client) as sw:              # reads and keeps the original pair
        sw.switch("en_US")                                  # EN baseline
        ...
        sw.switch("fr:fr_CA")                               # each target language
        ...
    # the original pair is restored here, also on an error

A pair is `<LanguageLocaleKey>:<LocaleSidKey>`; a language alone takes its default locale from
languages.yaml. Before any write the pair is checked against the active values of the org's
User picklists (describe, read live). After a write it is read back.

Only the role's own record is changed: the token's user must be the username of the run config
(`own_user_id`), and the update goes by that user's record ID. The calls are REST calls (sf_rest.SfRest);
a failed one is a LangError with the status and Salesforce's errorCode.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import yaml

from .sf_auth import FIX_LANGUAGE, AuthError, Role, clear_pending, pending_text, read_pending, soql_quote, write_pending
from .sf_rest import NetworkError, RestError, SfRest

LANGUAGES_FILE = Path(__file__).with_name("languages.yaml")
EXPECT = ("full", "partial", "none")


class LangError(Exception):
    pass


@dataclass(frozen=True)
class Pair:
    language: str
    locale: str

    def __str__(self) -> str:
        return f"{self.language}:{self.locale}"


@dataclass(frozen=True)
class Language:
    key: str
    locale: str
    expect: str
    notes: str = ""
    source: str = ""
    name: str = ""  # the language's English name, for reports; empty: the key is used


def load_languages(path: Path = LANGUAGES_FILE) -> dict[str, Language]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise LangError(f"cannot read {path}: {exc}") from exc
    languages = {}
    for key, entry in data.items():
        if not isinstance(key, str):
            raise LangError(f"{path}: language key {key!r} is not a string (quote it)")
        if not isinstance(entry, dict) or not entry.get("locale"):
            raise LangError(f"{path}: language '{key}' needs 'locale'")
        expect = entry.get("expect")
        if expect not in EXPECT:
            raise LangError(f"{path}: language '{key}': expect must be one of {', '.join(EXPECT)}")
        languages[key] = Language(key, str(entry["locale"]), expect,
                                  str(entry.get("notes") or ""), str(entry.get("source") or ""),
                                  str(entry.get("name") or ""))
    return languages


def parse_pair(spec: str, languages: dict[str, Language]) -> Pair:
    language, _, locale = spec.strip().partition(":")
    if not language:
        raise LangError(f"'{spec}': expected <language>[:<locale>], for example fr:fr_CA")
    if not locale:
        if language not in languages:
            raise LangError(f"'{language}' has no default locale in languages.yaml; give <language>:<locale>")
        locale = languages[language].locale
    return Pair(language, locale)


@contextmanager
def lang_errors(role: Role):
    """Turn a failed REST call (an answer that is not a success, no answer, an unusable login) into a LangError."""
    try:
        yield
    except (RestError, AuthError, NetworkError) as exc:
        raise LangError(f"{role.name} ({role.alias}): {exc}") from None


def own_user_id(role: Role, client: SfRest) -> str:
    """The record Id of the token's own user; refuses (LangError) when it is not the configured user."""
    with lang_errors(role):
        user_id, actual = client.whoami()
    if actual.lower() != role.username.lower():
        raise LangError(f"{role.name}: alias {role.alias} is {actual or 'unknown'}, expected "
                        f"{role.username}; refusing to change another user's language")
    return user_id


class LanguageSwitcher:
    def __init__(self, role: Role, client: SfRest, languages: dict[str, Language] | None = None):
        self.role = role
        self.client = client
        self.languages = load_languages() if languages is None else languages
        self.user_id: str | None = None
        self.original: Pair | None = None
        self._active: tuple[set[str], set[str]] | None = None
        self._dirty = False

    def _resolve_user(self) -> str:
        """The record ID of the alias's own user; refuses when it is not the configured user."""
        return own_user_id(self.role, self.client)

    def current(self) -> Pair:
        if self.user_id is None:
            self.user_id = self._resolve_user()
        soql = f"SELECT LanguageLocaleKey, LocaleSidKey FROM User WHERE Id = '{soql_quote(self.user_id)}'"
        with lang_errors(self.role):
            records = self.client.query(soql)
        if not records:
            raise LangError(f"{self.role.name}: user {self.user_id} not visible through the API")
        return Pair(str(records[0].get("LanguageLocaleKey")), str(records[0].get("LocaleSidKey")))

    def active_values(self) -> tuple[set[str], set[str]]:
        """Active values of User.LanguageLocaleKey and User.LocaleSidKey, read once from describe."""
        if self._active is None:
            with lang_errors(self.role):
                described = self.client.describe("User")
            fields = {f.get("name"): f for f in described.get("fields") or []}

            def active(name: str) -> set[str]:
                return {v["value"] for v in (fields.get(name) or {}).get("picklistValues") or [] if v.get("active")}

            self._active = active("LanguageLocaleKey"), active("LocaleSidKey")
            if not all(self._active):
                raise LangError("describe of User returned no LanguageLocaleKey/LocaleSidKey values")
        return self._active

    def _write(self, pair: Pair) -> None:
        with lang_errors(self.role):
            self.client.update("User", self.user_id, {"LanguageLocaleKey": pair.language, "LocaleSidKey": pair.locale})
        actual = self.current()
        if actual != pair:
            raise LangError(f"{self.role.name}: set {pair}, but the user has {actual}")

    # --- public ---------------------------------------------------------------------------

    def validate(self, pair: Pair) -> None:
        languages, locales = self.active_values()
        if pair.language not in languages:
            if pair.language in self.languages:
                raise LangError(f"language '{pair.language}' is in languages.yaml but not enabled in the org: "
                                "an admin must enable it (Setup > Language Settings)")
            raise LangError(f"'{pair.language}' is not an active language of the org; active: "
                            + ", ".join(sorted(languages)))
        if pair.locale not in locales:
            raise LangError(f"'{pair.locale}' is not an active locale of the org (User.LocaleSidKey)")

    def start(self) -> Pair:
        """Read and keep the original pair. Called by `with`; a second call keeps the first value.
        Refuses while an earlier run's language note says it did not put the language back: the current
        pair would then be that run's target, not the user's own (sf_auth: "The language note")."""
        if self.original is None:
            current = self.current()
            note = read_pending(self.role.username)
            if note is not None:
                if note["original"] != str(current):
                    raise LangError(pending_text(self.role, note, str(current))
                                    + f". Put it back first: {FIX_LANGUAGE}")
                clear_pending(self.role.username)
            self.original = current
        return self.original

    def restore_pending(self) -> Pair | None:
        """`setup language`: put back the usual pair that a run's language note names, after a run that could
        not. The same checks as a run's own write: the token's user is the configured one, in an org that
        userinfo names a sandbox (`own_user_id`), the pair is active in the org, the write goes by the user's
        record Id to the configured instance and is read back. The note is cleared only then. Returns the pair
        set back, or None when there is no note with a usual pair (the caller says what to do)."""
        note = read_pending(self.role.username)
        if note is None or not note["original"]:
            return None
        pair = parse_pair(note["original"], self.languages)
        if self.current() != pair:  # resolves the user first: who, and in which org
            self.validate(pair)
            self._write(pair)
        clear_pending(self.role.username)
        return pair

    def switch(self, spec: str) -> Pair:
        """Set `<language>[:<locale>]`, read it back; raises LangError before any write if invalid."""
        pair = parse_pair(spec, self.languages)
        self.validate(pair)
        self.start()
        write_pending(self.role.username, str(self.original), str(pair))  # before the first write
        self._dirty = True
        self._write(pair)
        return pair

    def restore(self) -> bool:
        """Put the original pair back. Safe to call again; returns True when it wrote."""
        if self.original is None or not self._dirty:
            return False
        wrote = False
        if self.current() != self.original:
            self._write(self.original)  # reads it back
            wrote = True
        clear_pending(self.role.username)
        self._dirty = False
        return wrote

    def __enter__(self) -> LanguageSwitcher:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.restore()
        except Exception as restore_exc:
            message = (f"could not restore {self.role.name} ({self.role.alias}) to {self.original}: {restore_exc}; "
                       f"put it back with: {FIX_LANGUAGE}")
            if exc is None:
                raise LangError(message) from restore_exc
            exc.add_note(message)  # keep the original error; the note tells what to fix by hand
