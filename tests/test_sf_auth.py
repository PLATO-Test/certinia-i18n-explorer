import subprocess
from pathlib import Path

import pytest

from certinia_i18n_explorer import sf_auth
from certinia_i18n_explorer.sf_auth import Role, check_role, main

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
    assert r.fix == sf_auth.fix_cmd() and "sf.ps1" not in r.fix


@pytest.mark.parametrize("message", [
    "invalid_grant: expired access/refresh token",
    "Error authenticating with the refresh token due to: INVALID_GRANT",
])
def test_expired_token_needs_relogin(message):
    r = check_role(ROLE, URL, runner(display_ok(), error("SfError", message)))
    assert r.status == "re-login"
    assert "sf_auth check --fix" in r.fix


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


def test_main_ok_never_prints_token(tmp_path, capsys):
    cfg = write_config(tmp_path, CONFIG)
    assert main(["check", "--config", str(cfg)], run=runner(display_ok(), query_ok())) == 0
    out = capsys.readouterr().out
    assert "ok" in out and FAKE_TOKEN not in out


def test_main_failure_exit_1(tmp_path, capsys):
    cfg = write_config(tmp_path, CONFIG)
    run = runner(error("NamedOrgNotFoundError", "No authorization information found", 2))
    assert main(["check", "--config", str(cfg)], run=run) == 1
    assert "To fix:" in capsys.readouterr().out


def test_config_rejects_same_username(tmp_path):
    cfg = write_config(tmp_path, f"""
instance_url: {URL}
roles:
  staff: {{alias: a, username: same@example.com}}
  manager: {{alias: b, username: SAME@example.com}}
""")
    assert main(["check", "--config", str(cfg)], run=runner(display_ok())) == 2


def test_config_requires_fields(tmp_path):
    cfg = write_config(tmp_path, "roles: {staff: {alias: a}}")
    assert main(["check", "--config", str(cfg)], run=runner(display_ok())) == 2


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


def test_defaults_come_from_the_working_folder(tmp_path, monkeypatch, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "run.yaml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    assert main(["check"], run=runner(display_ok(), query_ok())) == 0


def test_working_folder_falls_back_to_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("I18N_EXPLORER_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert sf_auth.default_config() == tmp_path / "config" / "run.yaml"


# --- ensure_login, --fix ---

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


def test_ensure_login_logs_in_once_then_continues():
    run = script(display=[error("NamedOrgNotFoundError", "none", 2), display_ok()], query=query_ok())
    logins = []
    result = sf_auth.ensure_login(ROLE, URL, run, login=lambda role, r, u: logins.append((role, r.status, u)))
    assert result.ok and logins == [(ROLE, "not-logged-in", URL)]


def test_ensure_login_still_wrong_after_login_stops():
    run = script(display=display_ok("boss@example.com.test"), query=query_ok("boss@example.com.test"))
    logins = []
    result = sf_auth.ensure_login(ROLE, URL, run, login=lambda *a: logins.append(a))
    assert result.status == "wrong-user" and len(logins) == 1


@pytest.mark.parametrize("query,status", [(query_ok(active=False), "inactive"),
                                          ((0, {"result": {"records": []}}), "error")])
def test_ensure_login_inactive_or_error_never_logs_in(query, status):
    logins = []
    result = sf_auth.ensure_login(ROLE, URL, script(display=display_ok(), query=query),
                                  login=lambda *a: logins.append(a))
    assert result.status == status and logins == []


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


def login_web_ok():
    return 0, {"status": 0, "result": {"accessToken": FAKE_TOKEN, "refreshToken": "5AepFAKE-refresh",
                                       "username": ROLE.username, "instanceUrl": URL}}


def test_interactive_login_warns_waits_and_runs_login_web(capsys):
    calls, asked = [], []

    def login_run(args):
        calls.append(args)
        return login_web_ok()

    login = sf_auth.interactive_login(login_run, browser="chrome", ask=asked.append)
    r = sf_auth.Result(ROLE.name, ROLE.alias, "not-logged-in", "never logged in")
    login(ROLE, r, URL)
    assert calls == [["org", "login", "web", "--instance-url", URL, "--alias", "ts-staff",
                      "--browser", "chrome", "--json"]]
    out = capsys.readouterr().out
    assert asked and "log out of Salesforce" in out and ROLE.username in out
    assert FAKE_TOKEN not in out and "5AepFAKE" not in out


def test_interactive_login_failure_shows_first_line_only(capsys):
    login = sf_auth.interactive_login(lambda a: error("AuthCodeExchangeError", "denied\nsecret stack"),
                                      ask=lambda p: "")
    login(ROLE, sf_auth.Result(ROLE.name, ROLE.alias, "re-login", ""), URL)
    out = capsys.readouterr().out
    assert "login web failed: AuthCodeExchangeError: denied" in out and "secret stack" not in out


def test_main_fix_logs_in_and_exits_0(tmp_path, capsys):
    cfg = write_config(tmp_path, CONFIG)
    run = script(display=[error("NamedOrgNotFoundError", "none", 2), display_ok()], query=query_ok())
    logins = []
    assert main(["check", "--fix", "--config", str(cfg)], run=run, login=lambda *a: logins.append(a)) == 0
    assert len(logins) == 1 and "To fix:" not in capsys.readouterr().out


def test_main_fix_skips_roles_that_are_ok(tmp_path):
    cfg = write_config(tmp_path, CONFIG)
    logins = []
    assert main(["check", "--fix", "--config", str(cfg)], run=runner(display_ok(), query_ok()),
                login=lambda *a: logins.append(a)) == 0
    assert logins == []


def test_main_fix_without_terminal_does_not_wait(tmp_path, capsys, monkeypatch):
    cfg = write_config(tmp_path, CONFIG)
    monkeypatch.setattr(sf_auth, "has_terminal", lambda: False)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("must not wait for input"))
    run = runner(error("NamedOrgNotFoundError", "No authorization information found", 2))
    assert main(["check", "--fix", "--config", str(cfg)], run=run) == 1
    out = capsys.readouterr().out
    assert "not a terminal" in out and "sf_auth check --fix" in out


def test_null_device_is_not_a_terminal(monkeypatch):
    # On Windows isatty() is true for NUL; has_terminal must still say no.
    import os

    with open(os.devnull, encoding="utf-8") as null:
        monkeypatch.setattr(sf_auth.sys, "stdin", null)
        assert sf_auth.has_terminal() is False


def test_interactive_login_eof_skips_login_web(capsys):
    def eof(_prompt):
        raise EOFError

    calls = []
    login = sf_auth.interactive_login(lambda a: calls.append(a) or login_web_ok(), ask=eof)
    login(ROLE, sf_auth.Result(ROLE.name, ROLE.alias, "not-logged-in", ""), URL)
    assert calls == [] and "login skipped" in capsys.readouterr().out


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


def test_missing_cli_makes_check_exit_2_with_the_install_command(tmp_path, capsys):
    cfg = write_config(tmp_path, CONFIG)
    assert main(["check", "--config", str(cfg), "--data-dir", str(tmp_path / "data")]) == 2
    assert sf_auth.sf_cli.install_cmd(tmp_path / "data") in capsys.readouterr().err


def test_check_uses_data_dir_and_names_it_in_the_fix(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("CLAUDE_PLUGIN_DATA", raising=False)
    fake_cli(tmp_path)
    seen = capture_run(monkeypatch)
    cfg = write_config(tmp_path, CONFIG)
    assert main(["check", "--config", str(cfg), "--data-dir", str(tmp_path)]) == 1  # `{"status": 0}` is no org
    assert str(tmp_path / "sf-home") == seen["env"]["HOME"]
    assert f'--data-dir "{tmp_path}"' in sf_auth.fix_cmd()


def test_alias_is_derived_or_kept(tmp_path):
    cfg = write_config(tmp_path, """
instance_url: https://platotech--test.sandbox.my.salesforce.com
roles:
  staff: {username: a@x.com}
  manager: {alias: certinia-manager, username: b@x.com}
""")
    _, sf, roles = sf_auth.load_config(cfg)
    assert sf is None and [r.alias for r in roles] == ["platotech--test-staff", "certinia-manager"]


def test_alias_cannot_be_derived_from_a_foreign_url(tmp_path):
    cfg = write_config(tmp_path, "instance_url: https://login.example.com\nroles: {staff: {username: a@x.com}}")
    with pytest.raises(sf_auth.ConfigError, match="alias"):
        sf_auth.load_config(cfg)
    ok = write_config(tmp_path, "instance_url: https://login.example.com\nroles: {staff: {alias: a, username: a@x.com}}")
    assert sf_auth.load_config(ok)[2][0].alias == "a"


def test_fix_cmd_names_the_data_folder_when_known(monkeypatch):
    monkeypatch.delenv("CLAUDE_PLUGIN_DATA", raising=False)
    assert sf_auth.fix_cmd() == sf_auth.FIX
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", "C:/a b")
    assert sf_auth.fix_cmd() == sf_auth.FIX + ' --data-dir "C:/a b"'


@pytest.mark.parametrize("status", ["not-logged-in", "re-login", "wrong-user"])
def test_auth_error_text_names_the_fix_and_no_pwsh(status, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", "C:/data")
    fix = sf_auth.fix_cmd()
    text = str(sf_auth.AuthError(sf_auth.Result("staff", "a", status, "d", fix)))
    assert fix in text and "sf.ps1" not in text and "by hand" not in text


def test_login_tokens_never_reach_the_output(tmp_path, capsys, monkeypatch):
    cfg = write_config(tmp_path, CONFIG)
    login = sf_auth.interactive_login(lambda args: login_web_ok(), ask=lambda p: "")
    calls = []

    def run(args):
        calls.append(args)
        return error("NamedOrgNotFoundError", "none", 2) if len(calls) == 1 else (display_ok() if args[1] == "display" else query_ok())

    assert main(["check", "--fix", "--config", str(cfg)], run=run, login=login) == 0
    seen = capsys.readouterr()
    assert FAKE_TOKEN not in seen.out + seen.err and "5AepFAKE" not in seen.out + seen.err


ACCESS = "00D5e000000AbCdE!AQ0AQFakeAccessToken.abc_123"
REFRESH = "5Aep861FakeRefreshToken.xyz_789"


@pytest.mark.parametrize("display, query", [
    (error("SfError", f"bad token {ACCESS} and {REFRESH}\nmore"), None),
    (display_ok(), error("SfError", f"session {ACCESS} refresh {REFRESH}")),
    (error("SfError", f"ECONNRESET while sending {REFRESH}"), None),
])
def test_cli_errors_never_carry_a_token(tmp_path, capsys, display, query):
    r = check_role(ROLE, URL, runner(display, query))
    assert ACCESS not in r.detail and REFRESH not in r.detail and "[redacted]" in r.detail
    cfg = write_config(tmp_path, CONFIG)
    main(["check", "--config", str(cfg)], run=runner(display, query))
    out = capsys.readouterr()
    assert all(t not in out.out + out.err for t in (ACCESS, REFRESH, "Fake"))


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
    assert "check --fix" in r.fix and path.exists()


def test_a_language_put_back_by_hand_clears_the_note(tmp_path, monkeypatch):
    path = note(tmp_path, monkeypatch)
    assert check_role(ROLE, URL, runner(display_ok(), query_ok())).ok
    assert not path.exists()


def test_an_unreadable_note_asks_for_the_settings_page(tmp_path, monkeypatch):
    path = note(tmp_path, monkeypatch, original="en_US:en_CA' OR x")
    r = check_role(ROLE, URL, runner(display_ok(), query_ok(language="fr", locale="fr_CA")))
    assert r.status == "language" and "unknown" in r.detail
    assert "Settings > Language" in r.fix and str(path) in r.fix


def test_fix_puts_the_usual_language_back(tmp_path, monkeypatch, capsys):
    path = note(tmp_path, monkeypatch)
    org = {"pair": ("fr", "fr_CA")}
    calls = []

    def run(args):
        calls.append(args)
        if args[:2] == ["org", "display"]:
            return display_ok("staff@example.com.test")
        if args[:3] == ["data", "update", "record"]:
            org["pair"] = ("en_US", "en_CA")
            return 0, {"status": 0, "result": {"id": "005000000000001AAA"}}
        return query_ok("staff@example.com.test", language=org["pair"][0], locale=org["pair"][1])

    cfg = write_config(tmp_path, CONFIG)
    assert main(["check", "--fix", "--config", str(cfg)], run=run) == 0
    update = next(a for a in calls if a[:3] == ["data", "update", "record"])
    assert update[update.index("--record-id") + 1] == "005000000000001AAA"
    assert update[update.index("--values") + 1] == "LanguageLocaleKey='en_US' LocaleSidKey='en_CA'"
    assert update[update.index("--target-org") + 1] == "ts-staff"
    assert not path.exists()
    assert "set back to en_US:en_CA" in capsys.readouterr().out


def test_fix_without_a_known_pair_writes_nothing(tmp_path, monkeypatch):
    note(tmp_path, monkeypatch, original="")
    run = runner(display_ok(), query_ok(language="fr", locale="fr_CA"))
    cfg = write_config(tmp_path, CONFIG)
    assert main(["check", "--fix", "--config", str(cfg)], run=run) == 1
    assert not any(a[:2] == ["data", "update"] for a in run.calls)


def test_the_note_keeps_the_first_pair(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    sf_auth.write_pending(ROLE.username, "en_US:en_CA", "en_US:en_US")
    sf_auth.write_pending(ROLE.username, "en_US:en_US", "fr:fr_CA")
    assert sf_auth.read_pending(ROLE.username)["original"] == "en_US:en_CA"
