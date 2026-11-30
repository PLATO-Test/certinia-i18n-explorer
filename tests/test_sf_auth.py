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
