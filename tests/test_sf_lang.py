
import pytest

from certinia_i18n_explorer import sf_auth, sf_lang
from certinia_i18n_explorer.sf_lang import LangError, LanguageSwitcher, Pair, load_languages, parse_pair
from certinia_i18n_explorer.sf_rest import Connector, cli_token
from sfdoubles import FAKE_TOKEN, INSTANCE, ROLE, FakeOrg, describe_result

def switcher(org, languages=None):
    connect = Connector(INSTANCE, cli_token(org.sf, INSTANCE), transport=org.http, sleep=lambda s: None)
    return LanguageSwitcher(ROLE, connect(ROLE), languages)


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
    assert org.updates[0][3] == {"LanguageLocaleKey": "fr", "LocaleSidKey": "fr_CA"}


def test_describe_is_read_once():
    org = FakeOrg()
    with switcher(org) as sw:
        sw.switch("fr")
        sw.switch("de")
    assert sum(c[2].endswith("/describe") for c in org.calls) == 1


def test_fails_when_the_value_does_not_apply():
    org = FakeOrg(ignore_update=True)
    sw = switcher(org)
    with pytest.raises(LangError, match="set fr:fr_CA, but the user has en_US:en_CA"):
        sw.switch("fr")


def test_update_error_shows_first_line_only():
    org = FakeOrg(fail_update=lambda v: "fr" in v)
    with pytest.raises(LangError) as info:
        switcher(org).switch("fr")
    assert "HTTP 400 INVALID_FIELD: boom" in str(info.value) and "stack" not in str(info.value)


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
    assert any("could not restore staff" in n and "en_US:en_CA" in n for n in info.value.__notes__)


def test_failed_restore_without_an_error_raises():
    org = FakeOrg("en_US", "en_CA", fail_update=lambda v: "en_CA" in v)
    with pytest.raises(LangError, match="could not restore staff .* to en_US:en_CA"):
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
    assert [c[2] for c in org.calls] == ["/services/oauth2/userinfo"]  # nothing but the identity check


def test_never_shows_the_token(capsys):
    org = FakeOrg(fail_update=lambda v: True)
    with pytest.raises(LangError) as info:
        switcher(org).switch("fr")
    shown = str(info.value) + repr(info.value) + capsys.readouterr().out
    assert FAKE_TOKEN not in shown


def test_a_swallowed_request_validation_failure_still_fails_the_teardown_check():
    """The code under test may catch Exception (restore, Session.call); the fake's refusal is recorded anyway."""
    import sfdoubles
    from certinia_i18n_explorer.sf_rest import Request

    org = FakeOrg()
    sw = switcher(org)
    sw.start()
    request = Request("PATCH", f"{INSTANCE}/services/data/v68.0/sobjects/User/005FAKE0000001",
                      {"Authorization": f"Bearer {FAKE_TOKEN}"}, b'{"Name": "x"}')  # a field the switcher never sets
    try:
        org.http(request)
    except Exception:  # swallowed, like production code that catches Exception
        pass
    assert sfdoubles.refused_requests() and "User update" in sfdoubles.refused_requests()[0]
    sfdoubles.REGISTRY.clear()  # the point is made; the autouse check would fail this test otherwise


# --- the language note (sf_auth "The language note") --------------------------------------------
def test_the_note_is_written_before_the_switch_and_cleared_after_the_restore(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    org = FakeOrg("en_US", "en_CA")
    at_the_write = []  # the note as each User update finds it
    org.fail_update = lambda values: at_the_write.append(sf_auth.read_pending(ROLE.username))  # None: it does not fail
    with switcher(org) as sw:
        assert sf_auth.read_pending(ROLE.username) is None
        sw.switch("en_US:en_US")
        sw.switch("fr")
        assert [note["original"] for note in at_the_write] == ["en_US:en_CA"] * 2
        assert sf_auth.read_pending(ROLE.username)["original"] == "en_US:en_CA"
    assert org.pair == Pair("en_US", "en_CA") and sf_auth.read_pending(ROLE.username) is None


def test_a_failed_restore_keeps_the_note_and_the_next_run_refuses(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    org = FakeOrg("en_US", "en_CA")
    sw = switcher(org)
    sw.start()
    sw.switch("fr")
    org.fail_update = lambda values: True
    with pytest.raises(LangError):
        sw.restore()
    assert org.pair == Pair("fr", "fr_CA") and sf_auth.read_pending(ROLE.username)["original"] == "en_US:en_CA"
    org.fail_update = None
    writes = len(org.updates)
    with pytest.raises(LangError, match=r"did not put it back.*usual en_US:en_CA.*/i18n-setup"):
        switcher(org).start()
    assert len(org.updates) == writes


def test_a_note_put_back_by_hand_is_cleared_at_the_start(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    sf_auth.write_pending(ROLE.username, "en_US:en_CA", "fr:fr_CA")
    assert switcher(FakeOrg("en_US", "en_CA")).start() == Pair("en_US", "en_CA")
    assert sf_auth.read_pending(ROLE.username) is None
