"""Switch the language and locale of a role's own User record (design §1 "Run cycle", §3).

A run uses one switcher per role:

    with LanguageSwitcher(role, run, instance_url) as sw:   # reads and keeps the original pair
        sw.switch("en_US")                                  # EN baseline
        ...
        sw.switch("fr:fr_CA")                               # each target language
        ...
    # the original pair is restored here, also on an error

A pair is `<LanguageLocaleKey>:<LocaleSidKey>`; a language alone takes its default locale from
languages.yaml. Before any write the pair is checked against the active values of the org's
User picklists (describe, read live). After a write it is read back.

Only the role's own record is changed: the alias's authenticated user must be the username of
the run config, and the update goes by that user's record ID.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .sf_auth import Role, Runner, _failure, soql_quote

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


class LanguageSwitcher:
    def __init__(self, role: Role, run: Runner, instance_url: str,
                 languages: dict[str, Language] | None = None):
        self.role = role
        self.run = run
        self.instance_url = instance_url
        self.languages = load_languages() if languages is None else languages
        self.user_id: str | None = None
        self.original: Pair | None = None
        self._active: tuple[set[str], set[str]] | None = None
        self._dirty = False

    # --- sf calls -------------------------------------------------------------------------

    def _sf(self, args: list[str]) -> dict:
        code, out = self.run([*args, "--target-org", self.role.alias, "--json"])
        if code != 0:
            r = _failure(self.role, out, self.instance_url)
            raise LangError(f"{self.role.name} ({self.role.alias}): {r.status}: {r.detail}"
                            + (f"; fix: {r.fix}" if r.fix else ""))
        return out.get("result") or {}

    def sf(self, args: list[str]) -> dict:
        """One sf call as the role (adds --target-org and --json); raises LangError on a failure."""
        return self._sf(args)

    def _resolve_user(self) -> str:
        """The record ID of the alias's own user; refuses when it is not the configured user."""
        actual = str(self._sf(["org", "display"]).get("username", ""))
        if actual.lower() != self.role.username.lower():
            raise LangError(f"{self.role.name}: alias {self.role.alias} is {actual or 'unknown'}, expected "
                            f"{self.role.username}; refusing to change another user's language")
        soql = f"SELECT Id, Username FROM User WHERE Username = '{soql_quote(actual)}'"
        records = self._sf(["data", "query", "--query", soql]).get("records") or []
        if not records or not records[0].get("Id"):
            raise LangError(f"{self.role.name}: user {actual} not visible through the API")
        return str(records[0]["Id"])

    def current(self) -> Pair:
        if self.user_id is None:
            self.user_id = self._resolve_user()
        soql = f"SELECT LanguageLocaleKey, LocaleSidKey FROM User WHERE Id = '{soql_quote(self.user_id)}'"
        records = self._sf(["data", "query", "--query", soql]).get("records") or []
        if not records:
            raise LangError(f"{self.role.name}: user {self.user_id} not visible through the API")
        return Pair(str(records[0].get("LanguageLocaleKey")), str(records[0].get("LocaleSidKey")))

    def active_values(self) -> tuple[set[str], set[str]]:
        """Active values of User.LanguageLocaleKey and User.LocaleSidKey, read once from describe."""
        if self._active is None:
            fields = {f.get("name"): f for f in self._sf(["sobject", "describe", "--sobject", "User"]).get("fields") or []}

            def active(name: str) -> set[str]:
                return {v["value"] for v in (fields.get(name) or {}).get("picklistValues") or [] if v.get("active")}

            self._active = active("LanguageLocaleKey"), active("LocaleSidKey")
            if not all(self._active):
                raise LangError("describe of User returned no LanguageLocaleKey/LocaleSidKey values")
        return self._active

    def _write(self, pair: Pair) -> None:
        self._sf(["data", "update", "record", "--sobject", "User", "--record-id", self.user_id,
                  "--values", f"LanguageLocaleKey={pair.language} LocaleSidKey={pair.locale}"])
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
        """Read and keep the original pair. Called by `with`; a second call keeps the first value."""
        if self.original is None:
            self.original = self.current()
        return self.original

    def switch(self, spec: str) -> Pair:
        """Set `<language>[:<locale>]`, read it back; raises LangError before any write if invalid."""
        pair = parse_pair(spec, self.languages)
        self.validate(pair)
        self.start()
        self._dirty = True
        self._write(pair)
        return pair

    def restore(self) -> bool:
        """Put the original pair back. Safe to call again; returns True when it wrote."""
        if self.original is None or not self._dirty:
            return False
        wrote = False
        if self.current() != self.original:
            self._write(self.original)
            wrote = True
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
                       "set it back by hand")
            if exc is None:
                raise LangError(message) from restore_exc
            exc.add_note(message)  # keep the original error; the note tells what to fix by hand
