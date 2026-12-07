import subprocess
from pathlib import Path

import pytest

from certinia_i18n_explorer import sf_auth
from certinia_i18n_explorer.sf_auth import Role, check_role, main

URL = "https://example--test.sandbox.my.salesforce.com"
FAKE_TOKEN = "00DFAKE!fake-access-token"
ROLE = Role("resource", "ts-resource", "staff@example.com.test")


def display_ok(username="staff@example.com.test"):
    return 0, {"status": 0, "result": {"username": username, "accessToken": FAKE_TOKEN,
                                       "instanceUrl": URL, "id": "00DFAKE"}}


def query_ok(username="staff@example.com.test", active=True):
    return 0, {"status": 0, "result": {"records": [{"Username": username, "IsActive": active}]}}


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
    assert r.fix == f".tools/sf.ps1 org login web --instance-url {URL} --alias ts-resource"


@pytest.mark.parametrize("message", [
    "invalid_grant: expired access/refresh token",
    "Error authenticating with the refresh token due to: INVALID_GRANT",
])
def test_expired_token_needs_relogin(message):
    r = check_role(ROLE, URL, runner(display_ok(), error("SfError", message)))
    assert r.status == "re-login"
    assert "org login web" in r.fix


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
  resource: {{alias: ts-resource, username: staff@example.com.test}}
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
  resource: {{alias: a, username: same@example.com}}
  approver: {{alias: b, username: SAME@example.com}}
""")
    assert main(["check", "--config", str(cfg)], run=runner(display_ok())) == 2


def test_config_requires_fields(tmp_path):
    cfg = write_config(tmp_path, "roles: {resource: {alias: a}}")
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
    r = sf_auth._failure(ROLE, payload, URL)
    assert code == -1 and r.status == "retry"


def test_defaults_come_from_the_working_folder(tmp_path, monkeypatch, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "run.yaml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    assert sf_auth.default_sf()[-1] == str(tmp_path / ".tools" / "sf.ps1")
    assert main(["check"], run=runner(display_ok(), query_ok())) == 0


def test_working_folder_falls_back_to_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("I18N_EXPLORER_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert sf_auth.default_config() == tmp_path / "config" / "run.yaml"


# --- frontdoor_url, --fix ---

FAKE_URL = f"{URL}/secur/frontdoor.jsp?otp=FAKE-ONE-TIME"
NETWORK = error("SfError", "getaddrinfo ENOTFOUND example.my.salesforce.com")


def org_open_ok():
    return 0, {"status": 0, "result": {"url": FAKE_URL, "orgId": "00DFAKE", "username": ROLE.username}}


def script(**by_command):
    """A runner answering per sf command ('display', 'query', 'open'); a list is consumed in order."""
    calls = []

    def run(args):
        calls.append(args)
        key = {"display": "display", "query": "query", "open": "open"}[args[1]]
        answer = by_command[key]
        return answer.pop(0) if isinstance(answer, list) else answer

    run.calls = calls
    return run


def no_sleep(_s):
    pass


def test_frontdoor_ok_opens_the_path():
    run = script(display=display_ok(), query=query_ok(), open=org_open_ok())
    assert sf_auth.frontdoor_url(ROLE, URL, run, "/lightning/n/pse__Timesheet_Entry") == FAKE_URL
    assert run.calls[-1] == ["org", "open", "--url-only", "--target-org", "ts-resource",
                             "--path", "/lightning/n/pse__Timesheet_Entry", "--json"]


@pytest.mark.parametrize("display,query,status", [
    (error("NamedOrgNotFoundError", "No authorization information found", 2), None, "not-logged-in"),
    (display_ok(), error("SfError", "invalid_grant: expired access/refresh token"), "re-login"),
    (display_ok("boss@example.com.test"), query_ok("boss@example.com.test"), "wrong-user"),
])
def test_frontdoor_without_a_person_stops_with_the_fix(display, query, status):
    run = script(display=display, query=query, open=org_open_ok())
    with pytest.raises(sf_auth.AuthError) as exc:
        sf_auth.frontdoor_url(ROLE, URL, run, sleep=no_sleep)
    assert exc.value.result.status == status
    assert "check --fix" in str(exc.value) and "org login web" in str(exc.value)
    assert not any(c[1] == "open" for c in run.calls)


def test_frontdoor_logs_in_once_then_continues():
    run = script(display=[error("NamedOrgNotFoundError", "none", 2), display_ok()],
                 query=query_ok(), open=org_open_ok())
    logins = []
    url = sf_auth.frontdoor_url(ROLE, URL, run, login=lambda role, r, u: logins.append((role, r.status, u)))
    assert url == FAKE_URL and logins == [(ROLE, "not-logged-in", URL)]


def test_frontdoor_still_wrong_after_login_stops():
    run = script(display=display_ok("boss@example.com.test"), query=query_ok("boss@example.com.test"),
                 open=org_open_ok())
    logins = []
    with pytest.raises(sf_auth.AuthError) as exc:
        sf_auth.frontdoor_url(ROLE, URL, run, login=lambda *a: logins.append(a))
    assert exc.value.result.status == "wrong-user" and len(logins) == 1


@pytest.mark.parametrize("query,status", [(query_ok(active=False), "inactive"),
                                          ((0, {"result": {"records": []}}), "error")])
def test_frontdoor_inactive_or_error_never_logs_in(query, status):
    logins = []
    with pytest.raises(sf_auth.AuthError) as exc:
        sf_auth.frontdoor_url(ROLE, URL, script(display=display_ok(), query=query),
                              login=lambda *a: logins.append(a))
    assert exc.value.result.status == status and logins == []


def test_frontdoor_retries_network_then_succeeds():
    sleeps = []
    run = script(display=display_ok(), query=[NETWORK, NETWORK, query_ok()], open=[NETWORK, org_open_ok()])
    assert sf_auth.frontdoor_url(ROLE, URL, run, sleep=sleeps.append) == FAKE_URL
    assert sleeps == [sf_auth.RETRY_WAIT_S] * 3


def test_frontdoor_gives_up_after_the_retries():
    run = script(display=display_ok(), query=NETWORK)
    with pytest.raises(sf_auth.AuthError) as exc:
        sf_auth.frontdoor_url(ROLE, URL, run, sleep=no_sleep)
    assert exc.value.result.status == "retry"
    assert sum(c[1] == "query" for c in run.calls) == sf_auth.RETRY_ATTEMPTS


def test_frontdoor_open_without_url_is_an_error():
    run = script(display=display_ok(), query=query_ok(), open=(0, {"result": {}}))
    with pytest.raises(sf_auth.AuthError, match="no URL"):
        sf_auth.frontdoor_url(ROLE, URL, run)


def test_frontdoor_never_prints_url_or_token(capsys):
    run = script(display=display_ok(), query=query_ok(), open=org_open_ok())
    sf_auth.frontdoor_url(ROLE, URL, run)
    run = script(display=display_ok(), query=query_ok(), open=error("SfError", "boom"))
    with pytest.raises(sf_auth.AuthError) as exc:
        sf_auth.frontdoor_url(ROLE, URL, run)
    printed = capsys.readouterr()
    for text in (printed.out, printed.err, str(exc.value)):
        assert FAKE_URL not in text and FAKE_TOKEN not in text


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
    assert calls == [["org", "login", "web", "--instance-url", URL, "--alias", "ts-resource",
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
    assert "not a terminal" in out and "org login web" in out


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
