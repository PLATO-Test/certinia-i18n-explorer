import json
from pathlib import Path

import pytest

from certinia_i18n_explorer import sf_lang
from certinia_i18n_explorer.sf_auth import Role
from certinia_i18n_explorer.sf_lang import LangError, LanguageSwitcher, Pair, load_languages, parse_pair

FIXTURE = Path(__file__).parent / "fixtures" / "user_locale_describe.json"
ROLE = Role("resource", "ts-resource", "staff@example.com.test")
USER_ID = "005FAKE0000001"
FAKE_TOKEN = "00DFAKE!fake-access-token"


def describe_result():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]


class FakeOrg:
    """A mocked sf runner with one User record; records every call."""

    def __init__(self, language="en_US", locale="en_CA", username="staff@example.com.test",
                 fail_update=None, ignore_update=False, stale_reads=0):
        self.pair = Pair(language, locale)
        self.username = username
        self.fail_update = fail_update  # a predicate on the update values, or None
        self.ignore_update = ignore_update
        self.stale_reads = stale_reads  # reads after an update that still return the old pair
        self.calls = []

    @property
    def updates(self):
        return [c for c in self.calls if c[:3] == ["data", "update", "record"]]

    def __call__(self, args):
        self.calls.append(args)
        assert args[-3:] == ["--target-org", ROLE.alias, "--json"]
        if args[:2] == ["org", "display"]:
            return 0, {"result": {"username": self.username, "accessToken": FAKE_TOKEN}}
        if args[:2] == ["sobject", "describe"]:
            return 0, {"result": describe_result()}
        if args[:2] == ["data", "query"]:
            soql = args[args.index("--query") + 1]
            if "SELECT Id, Username" in soql:
                return 0, {"result": {"records": [{"Id": USER_ID, "Username": self.username}]}}
            assert f"Id = '{USER_ID}'" in soql
            if self.stale_reads and self.updates:
                self.stale_reads -= 1
                return 0, {"result": {"records": [{"LanguageLocaleKey": "xx", "LocaleSidKey": "xx_XX"}]}}
            return 0, {"result": {"records": [{"LanguageLocaleKey": self.pair.language,
                                               "LocaleSidKey": self.pair.locale}]}}
        if args[:3] == ["data", "update", "record"]:
            assert args[args.index("--sobject") + 1] == "User"
            assert args[args.index("--record-id") + 1] == USER_ID
            values = args[args.index("--values") + 1]
            if self.fail_update and self.fail_update(values):
                return 1, {"name": "SfError", "message": "INVALID_FIELD: boom\nstack"}
            if not self.ignore_update:
                kv = dict(v.split("=", 1) for v in values.split())
                self.pair = Pair(kv["LanguageLocaleKey"], kv["LocaleSidKey"])
            return 0, {"result": {"id": USER_ID, "success": True}}
        raise AssertionError(f"unexpected call {args}")


def switcher(org, languages=None):
    return LanguageSwitcher(ROLE, org, "https://example.my.salesforce.com", languages)


# --- languages.yaml --------------------------------------------------------------------------

def test_languages_yaml_loads_with_string_keys():
    langs = load_languages()
    assert "no" in langs and False not in langs  # the bare YAML `no` trap
    assert langs["fr"].locale == "fr_CA"
    assert langs["en_US"].expect == "full"
    assert all(lang.source.startswith("https://help.certinia.com/") for lang in langs.values())


def test_languages_yaml_matches_the_org_describe():
    fields = {f["name"]: {v["value"] for v in f["picklistValues"] if v["active"]}
              for f in describe_result()["fields"]}
    langs = load_languages()
    assert set(langs) == fields["LanguageLocaleKey"]
    assert {lang.locale for lang in langs.values()} <= fields["LocaleSidKey"]


@pytest.mark.parametrize("text, message", [
    ("fr: {expect: full}", "needs 'locale'"),
    ("fr: {locale: fr_CA, expect: most}", "expect must be"),
    ("no: {locale: no_NO, expect: partial}", "not a string"),
])
def test_languages_yaml_errors(tmp_path, text, message):
    p = tmp_path / "languages.yaml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(LangError, match=message):
        load_languages(p)


def test_parse_pair_default_locale():
    langs = load_languages()
    assert parse_pair("fr", langs) == Pair("fr", "fr_CA")
    assert parse_pair("de:de_AT", langs) == Pair("de", "de_AT")
    with pytest.raises(LangError, match="no default locale"):
        parse_pair("xx", langs)
    with pytest.raises(LangError, match="expected"):
        parse_pair(":fr_CA", langs)


# --- read, set, verify -----------------------------------------------------------------------

def test_reads_the_original_and_switches():
    org = FakeOrg("en_US", "en_CA")
    with switcher(org) as sw:
        assert sw.original == Pair("en_US", "en_CA")
        assert sw.switch("fr") == Pair("fr", "fr_CA")
        assert org.pair == Pair("fr", "fr_CA")
        assert sw.switch("en_US:en_US") == Pair("en_US", "en_US")
    assert org.pair == Pair("en_US", "en_CA")
    values = org.updates[0][org.updates[0].index("--values") + 1]
    assert values == "LanguageLocaleKey=fr LocaleSidKey=fr_CA"


def test_describe_is_read_once():
    org = FakeOrg()
    with switcher(org) as sw:
        sw.switch("fr")
        sw.switch("de")
    assert sum(c[:2] == ["sobject", "describe"] for c in org.calls) == 1


def test_fails_when_the_value_does_not_apply():
    org = FakeOrg(ignore_update=True)
    sw = switcher(org)
    with pytest.raises(LangError, match="set fr:fr_CA, but the user has en_US:en_CA"):
        sw.switch("fr")


def test_update_error_shows_first_line_only():
    org = FakeOrg(fail_update=lambda v: "fr" in v)
    with pytest.raises(LangError) as info:
        switcher(org).switch("fr")
    assert "INVALID_FIELD: boom" in str(info.value) and "stack" not in str(info.value)


# --- restore ---------------------------------------------------------------------------------

def test_restores_after_an_error():
    org = FakeOrg("en_US", "en_CA")
    with pytest.raises(RuntimeError, match="agent crashed"):
        with switcher(org) as sw:
            sw.switch("fr")
            raise RuntimeError("agent crashed")
    assert org.pair == Pair("en_US", "en_CA")


def test_restores_when_the_read_back_fails_after_a_write():
    org = FakeOrg("en_US", "en_CA", stale_reads=1)
    with pytest.raises(LangError, match="but the user has xx:xx_XX"):
        with switcher(org) as sw:
            sw.switch("fr")
    assert len(org.updates) == 2
    assert org.pair == Pair("en_US", "en_CA")


def test_restore_twice_is_safe():
    org = FakeOrg("en_US", "en_CA")
    sw = switcher(org)
    with sw:
        sw.switch("fr")
    assert sw.restore() is False
    assert len(org.updates) == 2


def test_no_write_when_nothing_was_switched():
    org = FakeOrg()
    with switcher(org):
        pass
    assert org.updates == []


def test_restore_skips_the_write_when_already_original():
    org = FakeOrg("en_US", "en_US")
    with switcher(org) as sw:
        sw.switch("en_US")
    assert len(org.updates) == 1


def test_failed_restore_keeps_the_original_error():
    org = FakeOrg("en_US", "en_CA", fail_update=lambda v: "en_CA" in v)
    with pytest.raises(RuntimeError, match="agent crashed") as info:
        with switcher(org) as sw:
            sw.switch("fr")
            raise RuntimeError("agent crashed")
    assert any("could not restore resource" in n and "en_US:en_CA" in n for n in info.value.__notes__)


def test_failed_restore_without_an_error_raises():
    org = FakeOrg("en_US", "en_CA", fail_update=lambda v: "en_CA" in v)
    with pytest.raises(LangError, match="could not restore resource .* to en_US:en_CA"):
        with switcher(org) as sw:
            sw.switch("fr")


# --- validation and safety: no write ---------------------------------------------------------

@pytest.mark.parametrize("spec, message", [
    ("xx:fr_CA", "not an active language of the org"),
    ("fr:xx_XX", "not an active locale"),
    ("fr_CA", "no default locale"),  # fr_CA is only a locale in Salesforce
])
def test_invalid_pair_makes_no_write(spec, message):
    org = FakeOrg()
    with pytest.raises(LangError, match=message):
        with switcher(org) as sw:
            sw.switch(spec)
    assert org.updates == []


def test_language_in_config_but_not_enabled_in_the_org():
    org = FakeOrg()
    langs = {**load_languages(), "uk": sf_lang.Language("uk", "uk_UA", "none")}
    with pytest.raises(LangError, match="an admin must enable it"):
        switcher(org, langs).switch("uk")
    assert org.updates == []


def test_refuses_another_users_record():
    org = FakeOrg(username="boss@example.com.test")
    with pytest.raises(LangError, match="refusing to change another user"):
        with switcher(org) as sw:
            sw.switch("fr")
    assert org.updates == []
    assert not any(c[:2] == ["data", "query"] for c in org.calls)


def test_never_shows_the_token(capsys):
    org = FakeOrg(fail_update=lambda v: True)
    with pytest.raises(LangError) as info:
        switcher(org).switch("fr")
    assert FAKE_TOKEN not in str(info.value) + capsys.readouterr().out
