import subprocess
from pathlib import Path

import pytest

from certinia_i18n_explorer import sf_auth
from certinia_i18n_explorer.sf_auth import Role, check_role

URL = "https://example--test.sandbox.my.salesforce.com"
FAKE_TOKEN = "00DFAKE!fake-access-token"
ROLE = Role("staff", "ts-staff", "staff@example.com.test")


def display_ok(username="staff@example.com.test"):
    return 0, {"status": 0, "result": {"username": username, "accessToken": FAKE_TOKEN,
                                       "instanceUrl": URL, "id": "00DFAKE"}}


def query_ok(username="staff@example.com.test", active=True, language="en_US", locale="en_CA"):
    return 0, {"status": 0, "result": {"records": [{"Id": "005000000000001AAA", "Username": username,
                                                    "IsActive": active, "LanguageLocaleKey": language,
                                                    "LocaleSidKey": locale}]}}


def error(name, message, code=1):
    return code, {"name": name, "message": message, "status": code}


def runner(display, query=None):
    calls = []

    def run(args):
        calls.append(args)
        return display if args[:2] == ["org", "display"] else query

    run.calls = calls
    return run


def test_ok():
    run = runner(display_ok(), query_ok())
    r = check_role(ROLE, URL, run)
    assert r.ok and r.status == "ok"
    soql = run.calls[1][run.calls[1].index("--query") + 1]
    assert "Username = 'staff@example.com.test'" in soql


def test_missing_alias_prints_login_command():
    r = check_role(ROLE, URL, runner(error("NamedOrgNotFoundError", "No authorization information found", 2)))
    assert r.status == "not-logged-in"
    assert r.fix == sf_auth.fix_cmd() and "/i18n-setup" in r.fix and "sf.ps1" not in r.fix


@pytest.mark.parametrize("message", [
    "invalid_grant: expired access/refresh token",
    "Error authenticating with the refresh token due to: INVALID_GRANT",
])
def test_expired_token_needs_relogin(message):
    r = check_role(ROLE, URL, runner(display_ok(), error("SfError", message)))
    assert r.status == "re-login"
    assert "/i18n-setup" in r.fix


def test_expired_token_on_display():
    r = check_role(ROLE, URL, runner(error("RefreshTokenAuthError", "Error authenticating")))
    assert r.status == "re-login"


def test_network_error_is_retry_not_relogin():
    r = check_role(ROLE, URL, runner(display_ok(), error("SfError", "getaddrinfo ENOTFOUND example.my.salesforce.com")))
    assert r.status == "retry"
    assert "login" not in r.fix


def test_wrong_user():
    r = check_role(ROLE, URL, runner(display_ok("boss@example.com.test"), query_ok("boss@example.com.test")))
    assert r.status == "wrong-user"
    assert "boss@example.com.test" in r.detail and "log out" in r.fix


def test_username_match_is_case_insensitive():
    r = check_role(ROLE, URL, runner(display_ok("Staff@Example.com.test"), query_ok("Staff@Example.com.test")))
    assert r.ok


def test_inactive_user():
    r = check_role(ROLE, URL, runner(display_ok(), query_ok(active=False)))
    assert r.status == "inactive"


def test_user_not_visible():
    r = check_role(ROLE, URL, runner(display_ok(), (0, {"result": {"records": []}})))
    assert r.status == "error"


def test_unknown_error_shows_first_line_only():
    r = check_role(ROLE, URL, runner(display_ok(), error("SfError", "first line\nsecret stack")))
    assert r.status == "error" and r.detail == "SfError: first line"


def test_soql_quote():
    assert sf_auth.soql_quote("o'brien\\x@e.com") == "o\\'brien\\\\x@e.com"


def write_config(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "run.yaml"
    p.write_text(text, encoding="utf-8")
    return p


CONFIG = f"""
instance_url: {URL}
roles:
  staff: {{alias: ts-staff, username: staff@example.com.test}}
"""


def fake_proc(code, stdout="", stderr=""):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr=stderr)


def test_runner_reads_json_from_stderr(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: fake_proc(2, "", '{"name": "NamedOrgNotFoundError"}'))
    assert sf_auth.make_runner(["sf"])(["org", "display"]) == (2, {"name": "NamedOrgNotFoundError"})


def test_runner_timeout_is_network(monkeypatch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("sf", 1)

    monkeypatch.setattr(subprocess, "run", boom)
    code, payload = sf_auth.make_runner(["sf"])(["org", "display"])
    r = sf_auth._failure(ROLE, payload)
    assert code == -1 and r.status == "retry"


def test_working_folder_falls_back_to_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("I18N_EXPLORER_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert sf_auth.default_config() == tmp_path / "config" / "run.yaml"


# --- retries ---

NETWORK = error("SfError", "getaddrinfo ENOTFOUND example.my.salesforce.com")


def script(**by_command):
    """A runner answering per sf command ('display', 'query'); a list is consumed in order."""
    calls = []

    def run(args):
        calls.append(args)
        answer = by_command[{"display": "display", "query": "query"}[args[1]]]
        return answer.pop(0) if isinstance(answer, list) else answer

    run.calls = calls
    return run


def no_sleep(_s):
    pass


def test_the_check_retries_network_then_succeeds():
    sleeps = []
    run = script(display=display_ok(), query=[NETWORK, NETWORK, query_ok()])
    assert sf_auth.check_with_retry(ROLE, URL, run, sleep=sleeps.append).ok
    assert sleeps == [sf_auth.RETRY_WAIT_S] * 2


def test_the_check_gives_up_after_the_retries():
    run = script(display=display_ok(), query=NETWORK)
    result = sf_auth.check_with_retry(ROLE, URL, run, sleep=no_sleep)
    assert result.status == "retry"
    assert sum(c[1] == "query" for c in run.calls) == sf_auth.RETRY_ATTEMPTS


# --- the plugin's own CLI (sf_cli), aliases, fix texts ---

def fake_cli(data: Path):
    (data / "sf" / sf_auth.sf_cli.VERSION / "bin").mkdir(parents=True)
    (data / "sf" / sf_auth.sf_cli.VERSION / "bin" / "node.exe").write_text("")
    (data / "sf" / sf_auth.sf_cli.VERSION / "bin" / "run.js").write_text("")


def capture_run(monkeypatch):
    seen = {}

    def fake(argv, **kwargs):
        seen["argv"], seen["env"] = argv, kwargs.get("env")
        return fake_proc(0, '{"status": 0}')

    monkeypatch.setattr(subprocess, "run", fake)
    return seen


def test_the_plugins_cli_runs_node_with_the_login_in_the_data_folder(tmp_path, monkeypatch):
    fake_cli(tmp_path)
    seen = capture_run(monkeypatch)
    sf_auth.make_runner(None, data_dir=tmp_path)(["org", "display"])
    root = tmp_path / "sf" / sf_auth.sf_cli.VERSION
    assert seen["argv"] == [str(root / "bin" / "node.exe"), "--no-deprecation", str(root / "bin" / "run.js"),
                            "org", "display"]
    assert seen["env"]["HOME"] == seen["env"]["USERPROFILE"] == str(tmp_path / "sf-home")


def test_an_sf_command_from_the_config_runs_as_written(monkeypatch):
    seen = capture_run(monkeypatch)
    sf_auth.make_runner(["pwsh", "-File", "x.ps1"])(["org", "display"])
    assert seen["argv"] == ["pwsh", "-File", "x.ps1", "org", "display"] and seen["env"] is None


def test_alias_is_derived_or_kept(tmp_path):
    cfg = write_config(tmp_path, """
instance_url: https://platotech--test.sandbox.my.salesforce.com
roles:
  staff: {username: a@x.com}
  manager: {alias: certinia-manager, username: b@x.com}
""")
    _, sf, roles = sf_auth.load_config(cfg)
    assert sf is None and [r.alias for r in roles] == ["platotech--test-staff", "certinia-manager"]


@pytest.mark.parametrize("url", ["https://acme.my.salesforce.com", "https://login.salesforce.com",
                                 "https://test.salesforce.com", "https://acme.develop.my.salesforce.com",
                                 "https://login.example.com", "http://acme.sandbox.my.salesforce.com",
                                 "https://acme.sandbox.my.salesforce.com.evil.com"])
def test_load_config_refuses_a_url_that_is_not_a_sandbox(tmp_path, url):
    cfg = write_config(tmp_path, f"instance_url: {url}\nroles: {{staff: {{alias: a, username: a@x.com}}}}")
    with pytest.raises(sf_auth.ConfigError, match="is not a sandbox URL: this tool works only with a Salesforce sandbox"):
        sf_auth.load_config(cfg)


@pytest.mark.parametrize("url", ["https://acme--uat.sandbox.my.salesforce.com", "https://ACME.Sandbox.My.Salesforce.com/"])
def test_load_config_takes_a_sandbox_url(tmp_path, url):
    cfg = write_config(tmp_path, f"instance_url: {url}\nroles: {{staff: {{username: a@x.com}}}}")
    assert sf_auth.load_config(cfg)[0] == url


@pytest.mark.parametrize("status", ["not-logged-in", "re-login", "wrong-user"])
def test_auth_error_text_names_the_fix_and_no_pwsh(status, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", "C:/data")
    fix = sf_auth.fix_cmd()
    text = str(sf_auth.AuthError(sf_auth.Result("staff", "a", status, "d", fix)))
    assert fix in text and "sf.ps1" not in text and "by hand" not in text


ACCESS = "00DFAKEFAKEFAKE!fake-access-token.abc_123"  # the shape mask_tokens redacts, not a real token's
REFRESH = "5AepFakeRefreshToken.xyz_789"  # not "5Aep861...": GitHub push protection takes that for a real token


@pytest.mark.parametrize("display, query", [
    (error("SfError", f"bad token {ACCESS} and {REFRESH}\nmore"), None),
    (display_ok(), error("SfError", f"session {ACCESS} refresh {REFRESH}")),
    (error("SfError", f"ECONNRESET while sending {REFRESH}"), None),
])
def test_cli_errors_never_carry_a_token(tmp_path, capsys, display, query):
    r = check_role(ROLE, URL, runner(display, query))
    assert ACCESS not in r.detail and REFRESH not in r.detail and "[redacted]" in r.detail
    assert sf_auth.mask_tokens(f"{ACCESS} {REFRESH}") == "[redacted] [redacted]"


# --- the language note --------------------------------------------------------------------------
def note(tmp_path, monkeypatch, original="en_US:en_CA", target="fr:fr_CA"):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    path = sf_auth.pending_file(ROLE.username)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{{"original": "{original}", "target": "{target}", "since": "2026-12-10 19:30"}}')
    return path


def test_ok_shows_the_language_and_warns_when_it_is_not_english():
    assert check_role(ROLE, URL, runner(display_ok(), query_ok())).detail.endswith(", en_US:en_CA")
    r = check_role(ROLE, URL, runner(display_ok(), query_ok(language="de", locale="de_DE")))
    assert r.ok and "de:de_DE (not English" in r.detail


def test_a_language_left_by_a_run_fails_the_check_with_the_fix(tmp_path, monkeypatch, capsys):
    path = note(tmp_path, monkeypatch)
    r = check_role(ROLE, URL, runner(display_ok(), query_ok(language="fr", locale="fr_CA")))
    assert r.status == "language" and not r.ok
    assert "fr:fr_CA" in r.detail and "usual en_US:en_CA" in r.detail and "2026-12-10 19:30" in r.detail
    assert "/i18n-setup" in r.fix and "puts the usual language back" in r.fix and path.exists()


def test_a_language_put_back_by_hand_clears_the_note(tmp_path, monkeypatch):
    path = note(tmp_path, monkeypatch)
    assert check_role(ROLE, URL, runner(display_ok(), query_ok())).ok
    assert not path.exists()


def test_an_unreadable_note_asks_for_the_settings_page(tmp_path, monkeypatch):
    path = note(tmp_path, monkeypatch, original="en_US:en_CA' OR x")
    r = check_role(ROLE, URL, runner(display_ok(), query_ok(language="fr", locale="fr_CA")))
    assert r.status == "language" and "unknown" in r.detail
    assert "Settings > Language" in r.fix and str(path) in r.fix


def test_the_note_keeps_the_first_pair(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    sf_auth.write_pending(ROLE.username, "en_US:en_CA", "en_US:en_US")
    sf_auth.write_pending(ROLE.username, "en_US:en_US", "fr:fr_CA")
    assert sf_auth.read_pending(ROLE.username)["original"] == "en_US:en_CA"


# --- config shapes, masking, doctor's read-only check -------------------------------------------------
def test_config_rejects_same_username(tmp_path):
    cfg = write_config(tmp_path, f"""
instance_url: {URL}
roles:
  staff: {{alias: a, username: same@example.com}}
  manager: {{alias: b, username: SAME@example.com}}
""")
    with pytest.raises(sf_auth.ConfigError, match="different usernames"):
        sf_auth.load_config(cfg)


@pytest.mark.parametrize("text", [
    "roles: {staff: {alias: a}}",                       # no instance_url
    "just text",                                         # a scalar document
    "- a\n- b",                                          # a list document
    f"instance_url: {URL}\nroles: [staff, manager]",     # roles is a list
    f"instance_url: {URL}\nroles: {{staff: bob}}",       # a role that is not a mapping
    f"instance_url: {URL}\nroles: {{staff: {{username: [a]}}}}",
    f"instance_url: [{URL}]\nroles: {{staff: {{username: a@x.com}}}}",
    f"instance_url: {URL}\nsf_command: sf\nroles: {{staff: {{alias: a, username: a@x.com}}}}",
])
def test_config_with_the_wrong_shape_is_a_config_error(tmp_path, text):
    with pytest.raises(sf_auth.ConfigError):
        sf_auth.load_config(write_config(tmp_path, text))


@pytest.mark.parametrize("text", [
    "open https://x.my.salesforce.com/secur/frontdoor.jsp?otp=abc123&startURL=%2F now",
    "bad url https://x.my.salesforce.com/home?sid=00DFAKE123 here",
    "otp=SECRET and sid=SECRET2",
])
def test_login_links_are_masked_in_cli_errors(text):
    masked = sf_auth.mask_tokens(text)
    assert "SECRET" not in masked and "abc123" not in masked and "00DFAKE123" not in masked and "[redacted]" in masked


def test_check_role_leaves_a_language_note_that_is_back_when_asked_to(tmp_path, monkeypatch):
    path = note(tmp_path, monkeypatch)
    assert check_role(ROLE, URL, runner(display_ok(), query_ok()), clear_note=False).ok
    assert path.exists()
    assert check_role(ROLE, URL, runner(display_ok(), query_ok())).ok and not path.exists()


def test_check_role_reads_the_id_and_the_manager_in_the_one_user_query():
    run = runner(display_ok(), query_ok())
    r = check_role(ROLE, URL, run)
    soql = run.calls[1][run.calls[1].index("--query") + 1]
    assert "ManagerId" in soql and "Manager.Username" in soql and r.user["Id"] == "005000000000001AAA"


def test_the_login_runner_gets_extra_environment(monkeypatch):
    seen = capture_run(monkeypatch)
    sf_auth.make_runner(["sf"], extra_env={"SF_WEB_OAUTH_SERVER_TIMEOUT": "300000"})(["org", "display"])
    assert seen["env"]["SF_WEB_OAUTH_SERVER_TIMEOUT"] == "300000" and "PATH" in seen["env"]


def test_the_fix_texts_name_the_skill_and_no_old_command():
    for text in (sf_auth.FIX, sf_auth.FIX_WRONG_USER, sf_auth.FIX_LANGUAGE, sf_auth.fix_cmd()):
        assert "/i18n-setup" in text and "sf_auth" not in text and "--project" not in text
