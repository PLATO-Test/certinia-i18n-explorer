"""setup.py: the commands behind /i18n-setup. Local folders only; the sf CLI is `sfcli.FakeSf`."""

import asyncio
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import sfdoubles
from certinia_i18n_explorer import launcher, sf_auth, sf_cli, setup, usecases
from certinia_i18n_explorer.browser import BrowserSession, SetupError as BrowserSetupError
from certinia_i18n_explorer.texts import load_texts
from helpers import ROOT, fake_cli, load_sync_venv, local_org, unpacked_cli, write_usecase
from sfcli import LOGIN_ACCESS, LOGIN_REFRESH, MANAGER_USER, STAFF_USER, FakeSf, link_transport, sf_error
from sfdoubles import FRONTDOOR_SECRET, INSTANCE

URL = INSTANCE  # link_transport answers this instance only


@pytest.fixture(autouse=True)
def no_onedrive(monkeypatch):
    """No OneDrive (conftest.py gives every test a Claude config folder of its own: tmp_path / "claude")."""
    for name in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def work(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


@pytest.fixture
def data(tmp_path, monkeypatch):
    """The plugin's data folder; CLAUDE_PLUGIN_DATA points at it, as main() makes it, so a test can write a note."""
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(folder))
    return folder


def run_setup(work, data, *args, sf=None, transport=None, capsys=None):
    argv = ["--project-dir", str(work), "--data-dir", str(data), *args]
    kwargs = {"runner_factory": sf.factory, "transport": transport or link_transport(sf)} if sf else {}
    code = setup.main(argv, **kwargs)
    return code, capsys.readouterr().out if capsys else ""


def config(work, *, url=URL, staff=STAFF_USER, manager=MANAGER_USER, aliases=True):
    """A config/run.yaml with the aliases of FakeSf's world."""
    path = work / "config" / "run.yaml"
    path.parent.mkdir(exist_ok=True)
    a = lambda alias: f"    alias: {alias}\n" if aliases else ""  # noqa: E731
    path.write_text(f"instance_url: {url}\nroles:\n  staff:\n{a('ts-staff')}    username: {staff}\n"
                    f"  manager:\n{a('ts-manager')}    username: {manager}\n", encoding="utf-8")
    return path


# -- config ---------------------------------------------------------------------------------------
ARGS = ("config", "--instance-url", "https://example--test.sandbox.my.salesforce.com",
        "--staff", "staff@x.com.test", "--manager", "boss@x.com.test")


def test_config_writes_run_yaml_without_aliases_and_the_first_use_case(work, data, capsys):
    code, out = run_setup(work, data, *ARGS, capsys=capsys)
    assert code == 0 and out.splitlines()[0] == f"Working folder: {work.resolve()}"
    text = (work / "config" / "run.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Written by /i18n-setup; run it again") and "alias" not in text
    assert "examples/" not in text  # a marketplace install has no examples folder at hand
    url, sf_command, roles = sf_auth.load_config(work / "config" / "run.yaml")
    assert (url, sf_command) == ("https://example--test.sandbox.my.salesforce.com", None)
    assert [(r.name, r.alias, r.username) for r in roles] == [
        ("staff", "example--test-staff", "staff@x.com.test"), ("manager", "example--test-manager", "boss@x.com.test")]
    assert usecases.load("UC-01", work).role == "staff"
    assert "usecases/UC-01.md: written from the example. Edit it" in out


def test_config_turns_a_lightning_url_into_the_my_domain_url_and_says_so(work, data, capsys):
    code, out = run_setup(work, data, "config", "--instance-url",
                          "https://example--test.sandbox.lightning.force.com/lightning/page/home",
                          "--staff", "a@x.com", "--manager", "b@x.com", capsys=capsys)
    assert code == 0 and "using the My Domain URL https://example--test.sandbox.my.salesforce.com" in out
    assert sf_auth.load_config(work / "config" / "run.yaml")[0] == "https://example--test.sandbox.my.salesforce.com"


@pytest.mark.parametrize("url", ["https://example.com", "http://x.my.salesforce.com", "example", "https://login.salesforce.com"])
def test_config_refuses_a_bad_url_with_an_example(work, data, capsys, url):
    code, out = run_setup(work, data, "config", "--instance-url", url, "--staff", "a@x.com", "--manager", "b@x.com",
                          capsys=capsys)
    assert code == 2 and "Example: https://<name>.sandbox.my.salesforce.com" in out
    assert not (work / "config").exists()


@pytest.mark.parametrize("url", ["https://acme.my.salesforce.com", "https://acme.lightning.force.com/lightning/page/home",
                                 "https://acme.develop.my.salesforce.com"])
def test_config_refuses_a_production_url(work, data, capsys, url):
    code, out = run_setup(work, data, "config", "--instance-url", url, "--staff", "a@x.com", "--manager", "b@x.com",
                          capsys=capsys)
    assert code == 2 and "is not a sandbox: this tool works only with a Salesforce sandbox" in out
    assert not (work / "config").exists()


@pytest.mark.parametrize("staff,manager", [("not a user", "b@x.com"), ("a@x.com", "b x@y.com"), ("a@x.com", "A@X.com"),
                                           ("a: b@x.com", "c@x.com"), ("", "b@x.com")])
def test_config_refuses_bad_or_equal_usernames(work, data, capsys, staff, manager):
    code, out = run_setup(work, data, "config", "--instance-url", URL, "--staff", staff, "--manager", manager, capsys=capsys)
    assert code == 2 and not (work / "config").exists()


def test_config_with_the_same_values_is_unchanged_and_keeps_the_file(work, data, capsys):
    path = config(work, url="https://example--test.sandbox.my.salesforce.com", staff="staff@x.com.test",
                  manager="boss@x.com.test")
    before = path.read_text(encoding="utf-8")
    code, out = run_setup(work, data, *ARGS, capsys=capsys)
    assert code == 0 and "unchanged" in out and path.read_text(encoding="utf-8") == before
    assert not list(path.parent.glob("*.bak"))


def test_config_with_other_values_is_refused_naming_them_and_replace_keeps_a_copy(work, data, capsys):
    path = config(work)
    before = path.read_text(encoding="utf-8")
    code, out = run_setup(work, data, *ARGS, capsys=capsys)
    assert code == 1 and STAFF_USER in out and "--replace" in out and path.read_text(encoding="utf-8") == before
    code, out = run_setup(work, data, *ARGS, "--replace", capsys=capsys)
    assert code == 0 and (path.parent / "run.yaml.bak").read_text(encoding="utf-8") == before
    assert "staff@x.com.test" in path.read_text(encoding="utf-8")


def test_config_never_touches_a_file_it_cannot_read_without_replace(work, data, capsys):
    path = work / "config" / "run.yaml"
    path.parent.mkdir()
    path.write_text("roles: [unclosed", encoding="utf-8")
    code, out = run_setup(work, data, *ARGS, capsys=capsys)
    assert code == 1 and "cannot be used" in out and path.read_text(encoding="utf-8") == "roles: [unclosed"


def test_the_use_case_example_goes_only_into_an_empty_usecases_folder(work, data, capsys):
    (work / "usecases").mkdir()
    (work / "usecases" / "UC-07.md").write_text("mine", encoding="utf-8")
    run_setup(work, data, *ARGS, capsys=capsys)
    assert sorted(p.name for p in (work / "usecases").iterdir()) == ["UC-07.md"]
    run_setup(work, data, *ARGS, capsys=capsys)  # again: nothing new


def test_a_second_config_run_does_not_overwrite_an_edited_use_case(work, data, capsys):
    run_setup(work, data, *ARGS, capsys=capsys)
    (work / "usecases" / "UC-01.md").write_text("edited", encoding="utf-8")
    run_setup(work, data, *ARGS, capsys=capsys)
    assert (work / "usecases" / "UC-01.md").read_text(encoding="utf-8") == "edited"


def test_the_example_use_case_is_a_valid_use_case():
    usecases.parse((ROOT / "examples" / "usecase.md").read_text(encoding="utf-8"), Path("UC-01.md"))


def test_the_plugin_repo_is_refused_as_a_working_folder(data, capsys):
    code, out = run_setup(ROOT, data, "doctor", capsys=capsys)
    assert code == 2 and "plugin's own folder" in out


def test_output_is_ascii(capsys):
    setup.say("café — ok")
    assert capsys.readouterr().out.encode("ascii") == b"caf? ? ok\n"


@pytest.mark.parametrize("username", ["'a@x.com", "%a@x.com", "a+b'c@x-y.com", "a%40@x.com"])
def test_config_values_round_trip_through_yaml(work, data, capsys, username):
    code, out = run_setup(work, data, "config", "--instance-url", URL, "--staff", username, "--manager", "m@x.com", capsys=capsys)
    assert code == 0, out
    assert [r.username for r in sf_auth.load_config(work / "config" / "run.yaml")[2]] == [username, "m@x.com"]


# -- settings and the auth cache -----------------------------------------------------------------------
def settings_file(work):
    return work / ".claude" / "settings.local.json"


def test_settings_creates_the_file(work, data, capsys):
    code, out = run_setup(work, data, "settings", capsys=capsys)
    assert code == 0 and "Restart Claude Code" in out
    assert json.loads(settings_file(work).read_text(encoding="utf-8")) == {
        "permissions": {"allow": [setup.PERMISSION]}, "env": {"MCP_TIMEOUT": "300000"}}


def test_settings_merges_keeps_every_other_key_and_is_idempotent(work, data, capsys):
    settings_file(work).parent.mkdir()
    settings_file(work).write_text(json.dumps({"model": "x", "permissions": {"allow": ["Bash(ls)"], "deny": ["a"]},
                                               "env": {"A": "1", "MCP_TIMEOUT": "99"}}), encoding="utf-8")
    run_setup(work, data, "settings", capsys=capsys)
    merged = json.loads(settings_file(work).read_text(encoding="utf-8"))
    assert merged == {"model": "x", "permissions": {"allow": ["Bash(ls)", setup.PERMISSION], "deny": ["a"]},
                      "env": {"A": "1", "MCP_TIMEOUT": "99"}}  # an MCP_TIMEOUT that is set stays
    before = settings_file(work).read_text(encoding="utf-8")
    code, out = run_setup(work, data, "settings", capsys=capsys)
    assert code == 0 and "already set" in out and settings_file(work).read_text(encoding="utf-8") == before


@pytest.mark.parametrize("text", ["{not json", "[1, 2]", '{"permissions": []}', '{"permissions": {"allow": "x"}}',
                                  '{"env": ["a"]}'])
def test_settings_never_touches_a_file_of_the_wrong_shape(work, data, capsys, text):
    settings_file(work).parent.mkdir()
    settings_file(work).write_text(text, encoding="utf-8")
    code, _ = run_setup(work, data, "settings", capsys=capsys)
    assert code == 1 and settings_file(work).read_text(encoding="utf-8") == text
    assert not [p for p in settings_file(work).parent.iterdir() if p != settings_file(work)]  # no temp file left


def auth_cache(tmp_path):
    return tmp_path / "claude" / "mcp-needs-auth-cache.json"


def test_clear_auth_cache_removes_the_servers_entry_and_keeps_the_rest(tmp_path, work, data, capsys):
    cache = auth_cache(tmp_path)
    cache.parent.mkdir()
    cache.write_text(json.dumps({setup.SERVER_KEY: {"timestamp": 1, "id": "x"}, "other": {"id": "y"}}), encoding="utf-8")
    code, out = run_setup(work, data, "clear-auth-cache", capsys=capsys)
    assert code == 0 and "removed" in out and json.loads(cache.read_text(encoding="utf-8")) == {"other": {"id": "y"}}
    code, out = run_setup(work, data, "clear-auth-cache", capsys=capsys)
    assert code == 0 and "nothing to remove" in out


def test_clear_auth_cache_with_no_file_or_a_bad_file(tmp_path, work, data, capsys):
    assert run_setup(work, data, "clear-auth-cache", capsys=capsys)[1].endswith("nothing to remove\n")
    cache = auth_cache(tmp_path)
    cache.parent.mkdir()
    cache.write_text("{broken", encoding="utf-8")
    code, _ = run_setup(work, data, "clear-auth-cache", capsys=capsys)
    assert code == 1 and cache.read_text(encoding="utf-8") == "{broken"


# -- the doctor rows without Salesforce ------------------------------------------------------------------
def make_ctx(work, data=None, error="no data folder"):
    return setup.Context(work, data, "" if data else error, out=lambda t: None)


def test_row_plugin(work, data, tmp_path):
    assert setup.row_plugin(make_ctx(work, data)).status == "ok"
    row = setup.row_plugin(make_ctx(work, tmp_path / "missing"))
    assert row.status == "fail" and "start Claude Code with the plugin once" in row.fix
    assert setup.row_plugin(make_ctx(work, None)).status == "fail"


def test_row_folder_warns_under_onedrive(work, tmp_path, monkeypatch):
    assert setup.row_folder(make_ctx(work)).status == "ok"
    monkeypatch.setenv("OneDrive", str(tmp_path))
    row = setup.row_folder(make_ctx(work))
    assert row.status == "warn" and "OneDrive" in row.fix
    monkeypatch.setenv("OneDrive", str(tmp_path / "elsewhere"))
    assert setup.row_folder(make_ctx(work)).status == "ok"


@pytest.mark.parametrize("found,status", [((0, 9, 0), "ok"), ((0, 10, 2), "ok"), ((0, 8, 9), "fail"), (None, "fail")])
def test_row_uv(monkeypatch, work, found, status):
    monkeypatch.setattr(setup, "_uv_version", lambda: found)
    row = setup.row_uv(make_ctx(work))
    assert row.status == status and (status == "ok" or "winget install --id=astral-sh.uv" in row.fix)


def test_row_environment_compares_the_stamp_with_the_lock_file(work, data):
    ctx = make_ctx(work, data)
    assert setup.row_environment(ctx).status == "fail"  # no stamp
    (data / "venv").mkdir()
    (data / "venv" / setup.STAMP).write_text("old", encoding="utf-8")
    row = setup.row_environment(ctx)
    assert row.status == "fail" and "restart Claude Code in the working folder" in row.fix
    (data / "venv" / setup.STAMP).write_text(hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(), encoding="utf-8")
    assert setup.row_environment(ctx).status == "ok"
    assert setup.row_environment(make_ctx(work)).status == "skip"


def test_the_stamp_name_is_the_hooks():
    assert setup.STAMP == re.search(r'STAMP = "([^"]+)"', (ROOT / "hooks" / "sync_venv.py").read_text(encoding="utf-8"))[1]


def test_row_chromium(monkeypatch, work, tmp_path):
    exe = tmp_path / "chrome.exe"
    exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(setup, "_chromium_path", lambda: exe)
    assert setup.row_chromium(make_ctx(work)).status == "ok"
    monkeypatch.setattr(setup, "_chromium_path", lambda: tmp_path / "gone.exe")
    row = setup.row_chromium(make_ctx(work))
    assert row.status == "fail" and row.fix == "setup install-chromium"


def test_chromium_lives_in_the_data_folder_named_by_the_hook_and_the_server(work, data, monkeypatch, capsys):
    sync_venv = load_sync_venv(monkeypatch)
    assert setup.BROWSERS_DIR == sync_venv.BROWSERS_DIR
    server = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["explorer"]
    assert server["env"]["PLAYWRIGHT_BROWSERS_PATH"] == f"${{CLAUDE_PLUGIN_DATA}}/{setup.BROWSERS_DIR}"
    # main sets it for the chromium row (the skill's shell never sees .mcp.json's env)
    seen = []
    monkeypatch.setattr(setup, "run_doctor", lambda ctx: seen.append(os.environ["PLAYWRIGHT_BROWSERS_PATH"]) or [])
    assert run_setup(work, data, "doctor", capsys=capsys)[0] == 0
    assert seen == [str(data / "ms-playwright")]


def fake_install(monkeypatch, outcomes, exe):
    """Stand-in installs: each call pops (exit code, output, whether chrome.exe exists afterwards)."""
    calls = []

    def run_install(env, timeout):
        assert 0 < timeout <= setup.INSTALL_CHROMIUM_TIMEOUT_S  # one deadline for both attempts
        calls.append(env["PLAYWRIGHT_BROWSERS_PATH"])
        code, text, present = outcomes.pop(0)
        if present:
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text("", encoding="utf-8")
        return code, text

    monkeypatch.setattr(setup, "run_install", run_install)
    monkeypatch.setattr(setup, "_chromium_path", lambda: exe)
    return calls


def test_install_chromium_runs_this_environments_playwright_into_the_data_folder(work, data, monkeypatch, capsys):
    assert setup.install_chromium_command() == [sys.executable, "-P", "-m", "playwright", "install", "--no-shell",
                                                "chromium"]
    exe = data / "ms-playwright" / "chromium-1194" / "chrome-win" / "chrome.exe"
    calls = fake_install(monkeypatch, [(0, "", True)], exe)
    code, out = run_setup(work, data, "install-chromium", capsys=capsys)
    assert code == 0 and "Chromium installed" in out and calls == [str(data / "ms-playwright")]
    code, out = run_setup(work, data / "missing", "install-chromium", capsys=capsys)
    assert code == 1 and len(calls) == 1  # no data folder: nothing runs


def test_install_chromium_failure_shows_the_error_lines_not_progress_or_stack_frames(work, data, monkeypatch, capsys):
    output = ("Downloading Chromium 141.0.7390.37 (playwright build v1194)\x1b[2m from https://cdn.example/x.zip\x1b[22m\n"
              "|■■■■■■■■                                                                        |  10% of 148.9 MiB\n"
              "Error: connect ECONNREFUSED 127.0.0.1:9 via http://user:secret@proxy.example:8080\n"
              "    at TCPConnectWrap.afterConnect [as oncomplete] (node:net:1637:16) {\n"
              "  errno: -4078,\n"
              "}\n"
              "Failed to install browsers\n"
              "Error: Failed to download Chromium 141.0.7390.37 (playwright build v1194), caused by\n"
              "Error: Download failure, code=1\n"
              "    at ChildProcess.<anonymous> (C:\\x\\browserFetcher.js:94:32)\n")
    exe = data / "ms-playwright" / "chromium-1194" / "chrome-win" / "chrome.exe"
    fake_install(monkeypatch, [(1, output, False)], exe)
    code, out = run_setup(work, data, "install-chromium", capsys=capsys)
    assert code == 1
    assert ("the Chromium install failed (exit code 1): Error: connect ECONNREFUSED 127.0.0.1:9 via "
            "http://***@proxy.example:8080 / Error: Failed to download Chromium 141.0.7390.37 (playwright build "
            "v1194), caused by / Error: Download failure, code=1") in out
    assert "secret" not in out and "afterConnect" not in out
    out.encode("ascii")
    # no Error line: the last lines that say something, without progress and colour codes
    assert setup.diagnostic(output.split("Error")[0] + "Failed to install browsers\n") == (
        "Downloading Chromium 141.0.7390.37 (playwright build v1194) from https://cdn.example/x.zip / "
        "Failed to install browsers")


def test_install_chromium_reinstalls_a_build_whose_marker_outlived_chrome_exe(work, data, monkeypatch, capsys):
    """Playwright skips a build with its completion marker even when chrome.exe is gone (an antivirus): the
    build folder, the plugin's own, is removed and installed once more; if that does not help either, it fails."""
    build = data / "ms-playwright" / "chromium-1194"
    exe = build / "chrome-win" / "chrome.exe"
    build.mkdir(parents=True)
    (build / "INSTALLATION_COMPLETE").write_text("", encoding="utf-8")
    calls = fake_install(monkeypatch, [(0, "", False), (0, "", True)], exe)
    code, out = run_setup(work, data, "install-chromium", capsys=capsys)
    assert code == 0 and len(calls) == 2 and "chromium-1194 is incomplete" in out and exe.exists()
    assert not (build / "INSTALLATION_COMPLETE").exists()  # the first build was removed
    exe.unlink()
    calls = fake_install(monkeypatch, [(0, "", False), (0, "", False)], exe)
    code, out = run_setup(work, data, "install-chromium", capsys=capsys)
    assert code == 1 and len(calls) == 2 and "Chromium is still missing after the install" in out


def test_install_chromium_leaves_a_build_outside_the_browser_folder_alone(work, data, tmp_path, monkeypatch, capsys):
    build = tmp_path / "other" / "chromium-1194"
    build.mkdir(parents=True)
    marker = build / "INSTALLATION_COMPLETE"
    marker.touch()
    calls = fake_install(monkeypatch, [(0, "", False)] * 2, build / "chrome-win" / "chrome.exe")
    code, out = run_setup(work, data, "install-chromium", capsys=capsys)
    assert code == 1 and "Chromium is still missing" in out
    assert marker.exists() and len(calls) == 1


@pytest.mark.skipif(os.name != "nt", reason="ends the tree with taskkill")
@pytest.mark.parametrize("killer", ["setup", "launcher"])
def test_install_chromium_timeout_ends_the_whole_process_tree(tmp_path, monkeypatch, killer):
    """Playwright's entry point runs a Node child that holds the output: at the timeout both end, and the wait
    returns (the output goes to a file, not a pipe the child keeps open)."""
    if killer == "launcher":  # exercise both tree killers with the same timed-out parent and child
        monkeypatch.setattr(setup, "kill_tree", lambda proc: launcher.Child.kill_tree(SimpleNamespace(proc=proc)))
    pid_file = tmp_path / "grandchild.pid"
    child = ("import subprocess, sys, time\n"
             f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
             f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
             "time.sleep(120)\n")
    monkeypatch.setattr(setup, "install_chromium_command", lambda: [sys.executable, "-c", child])
    monkeypatch.setattr(setup, "INSTALL_CHROMIUM_TIMEOUT_S", 3)
    started = time.monotonic()
    with pytest.raises(setup.SetupError, match="did not finish in 0 minutes and was stopped"):
        setup.run_install(dict(os.environ))
    assert time.monotonic() - started < 30
    pid = pid_file.read_text(encoding="utf-8")
    listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, encoding="utf-8",
                            errors="replace", check=True).stdout
    assert f" {pid} " not in listed


def test_the_servers_missing_chromium_error_is_the_catalogs(monkeypatch, tmp_path):
    """BrowserSession.start with no Chromium where Playwright looks: the error the agent reads is the catalog's."""
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "empty"))
    texts = load_texts()
    session = BrowserSession(base_url="http://127.0.0.1:9/", messages=texts, org=local_org("http://127.0.0.1:9"))
    with pytest.raises(BrowserSetupError) as caught:
        asyncio.run(session.start())
    assert str(caught.value) == texts.msg("chromium_missing") and "/i18n-setup" in str(caught.value)


def test_row_config_rejects_every_wrong_shape(work):
    path = work / "config" / "run.yaml"
    path.parent.mkdir()
    for text in ("just text", "- a\n- b", f"instance_url: {URL}\nroles: [staff]", f"instance_url: {URL}\nroles: {{staff: bob}}",
                 "roles: {}"):
        path.write_text(text, encoding="utf-8")
        found = setup.Findings()
        row = setup.row_config(make_ctx(work), found)
        assert row.status == "fail" and row.fix.startswith("setup config") and found.config is None, text
    assert setup.row_config(make_ctx(work), setup.Findings()).detail  # a message, never a traceback


def test_row_config_needs_both_roles(work):
    path = work / "config" / "run.yaml"
    path.parent.mkdir()
    path.write_text(f"instance_url: {URL}\nroles: {{staff: {{alias: a, username: a@x.com}}}}", encoding="utf-8")
    row = setup.row_config(make_ctx(work), setup.Findings())
    assert row.status == "fail" and "no role manager" in row.detail
    config(work)
    found = setup.Findings()
    assert setup.row_config(make_ctx(work), found).status == "ok" and found.config is not None
    assert setup.row_config(make_ctx(work / "elsewhere"), setup.Findings()).status == "fail"


def test_row_sf_cli(work, data):
    found = setup.Findings()
    row = setup.row_sf_cli(make_ctx(work, data), found)
    assert row.status == "fail" and row.fix == "setup install" and not found.cli_ok
    fake_cli(data, "1.0.0")
    row = setup.row_sf_cli(make_ctx(work, data), found)
    assert row.status == "warn" and "1.0.0" in row.detail and sf_cli.VERSION in row.detail and found.cli_ok
    fake_cli(data)
    row = setup.row_sf_cli(make_ctx(work, data), setup.Findings())
    assert row.status == "ok" and "1.0.0" in row.detail  # the older folder is listed


def test_row_sf_cli_with_an_override_is_not_checked_further(work, data):
    found = setup.Findings(config=("u", ["pwsh", "-File", "sf.ps1"], []))
    row = setup.row_sf_cli(make_ctx(work, data), found)
    assert row.status == "ok" and row.detail == "override: pwsh -File sf.ps1" and found.cli_ok


def found_with_roles(*names):
    return setup.Findings(config=(URL, None, [sf_auth.Role(n, n, f"{n}@x.com") for n in names]))


def test_row_use_cases(work):
    found = found_with_roles("staff", "manager")
    row = setup.row_use_cases(make_ctx(work), found)
    assert row.status == "fail" and "setup config creates UC-01.md" in row.fix
    write_usecase(work)
    assert setup.row_use_cases(make_ctx(work), found).detail == "UC-01 (staff)"
    write_usecase(work, "ghost", "UC-02")
    row = setup.row_use_cases(make_ctx(work), found)
    assert row.status == "fail" and row.detail == "to fix: UC-02.md; ok: UC-01 (staff)"
    assert "the role `ghost` is not in config/run.yaml, whose roles are staff, manager" in row.fix
    assert "UC-01.md" not in row.fix
    (work / "usecases" / "UC-02.md").unlink()
    (work / "usecases" / "bad name.md").write_text("x", encoding="utf-8")
    row = setup.row_use_cases(make_ctx(work), found)
    assert row.status == "fail" and "bad name.md" in row.detail and "for example to `bad_name.md`" in row.fix


def test_the_use_case_messages_are_indented_under_to_fix(work):
    (work / "usecases").mkdir()
    (work / "usecases" / "UC-01.md").write_text("# UC-01 Title\n\nDo it.\n", encoding="utf-8")
    table = setup.format_table([setup.row_use_cases(make_ctx(work), found_with_roles("staff", "manager"))])
    assert "use cases  fail    to fix: UC-01.md\n" in table
    fix = table.split("To fix:\n")[1].split("\n")
    assert fix[0] == "  use cases: change the files as these messages say:"
    assert "UC-01.md: the file must start with the role" in fix[1] and fix[1].startswith("    ")
    assert fix[2:] == ["", *(" " * 10 + line for line in ("---", "role: staff", "---", "# UC-01 <title>"))]


def test_row_settings_finds_the_entries_in_any_of_the_three_files(work, tmp_path):
    row = setup.row_settings(make_ctx(work))
    assert row.status == "warn" and row.fix == "setup settings"
    assert "tool permission" in row.detail and "MCP_TIMEOUT" in row.detail
    (work / ".claude").mkdir()
    one_tool = {"permissions": {"allow": [setup.PERMISSION + "__start_run"]}}
    (work / ".claude" / "settings.json").write_text(json.dumps(one_tool), encoding="utf-8")
    assert setup.row_settings(make_ctx(work)).detail == "missing: MCP_TIMEOUT"
    (tmp_path / "claude").mkdir()
    (tmp_path / "claude" / "settings.json").write_text(json.dumps({"env": {"MCP_TIMEOUT": "1"}}), encoding="utf-8")
    assert setup.row_settings(make_ctx(work)).status == "ok"
    (work / ".claude" / "settings.local.json").write_text("{broken", encoding="utf-8")  # an unreadable file is skipped
    assert setup.row_settings(make_ctx(work)).status == "ok"


def test_row_mcp_cache(tmp_path, work):
    assert setup.row_mcp_cache(make_ctx(work)).status == "ok"
    cache = auth_cache(tmp_path)
    cache.parent.mkdir()
    cache.write_text("{}", encoding="utf-8")
    assert setup.row_mcp_cache(make_ctx(work)).status == "ok"
    cache.write_text(json.dumps({setup.SERVER_KEY: {"id": "x"}}), encoding="utf-8")
    row = setup.row_mcp_cache(make_ctx(work))
    assert row.status == "fail" and row.fix == "setup clear-auth-cache, then restart Claude Code"
    cache.write_text("{broken", encoding="utf-8")
    assert setup.row_mcp_cache(make_ctx(work)).status == "warn"


def test_a_check_that_raises_becomes_its_own_row():
    def boom():
        raise RuntimeError(f"bad {LOGIN_ACCESS}\nsecond line")

    row = setup.safely("x", boom)
    assert row.status == "fail" and "RuntimeError: bad [redacted]" in row.detail and "second line" not in row.detail


def test_a_call_the_fake_cli_refuses_fails_the_test_even_when_doctor_makes_it_a_row():
    """safely() turns the fake's refusal into an ordinary fail row; the refusal is recorded all the same, so the
    autouse check in conftest.py fails a doctor test that would otherwise pass on its exit code."""
    row = setup.safely("role staff", lambda: FakeSf().run(["org", "list"]))
    assert row.status == "fail" and "unexpected sf call" in sfdoubles.refused_requests()[0]
    sfdoubles.REGISTRY.clear()  # the point is made; the autouse check would fail this test otherwise


def quiet_machine(monkeypatch, tmp_path):
    exe = tmp_path / "chrome.exe"
    exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(setup, "_uv_version", lambda: (0, 9, 5))
    monkeypatch.setattr(setup, "_chromium_path", lambda: exe)


def test_doctor_from_nothing_shows_the_role_rows_as_skip_and_is_ascii(work, tmp_path, monkeypatch, capsys):
    quiet_machine(monkeypatch, tmp_path)
    code, out = run_setup(work, tmp_path / "no-data", "doctor", capsys=capsys)
    out.encode("ascii")
    assert code == 1 and re.search(r"role staff\s+skip", out) and re.search(r"role manager\s+skip", out)
    assert re.search(r"config\s+fail", out) and re.search(r"sf cli\s+fail", out) and "To fix:" in out
    assert "setup config" in out and "setup install" in out


# -- the roles ------------------------------------------------------------------------------------------
def world(work, data, tmp_path, monkeypatch, sf=None, with_cli=True, **cfg):
    quiet_machine(monkeypatch, tmp_path)
    config(work, **cfg)
    write_usecase(work)
    if with_cli:
        fake_cli(data)
    (data / "venv").mkdir(exist_ok=True)
    (data / "venv" / setup.STAMP).write_text(hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(), encoding="utf-8")
    settings_file(work).parent.mkdir(exist_ok=True)
    settings_file(work).write_text(json.dumps({"permissions": {"allow": [setup.PERMISSION]}, "env": {"MCP_TIMEOUT": "1"}}),
                                   encoding="utf-8")
    return sf or FakeSf(logged_in=(STAFF_USER, MANAGER_USER), aliases={"ts-staff": STAFF_USER, "ts-manager": MANAGER_USER})


def doctor(work, data, sf, capsys, **kw):
    return run_setup(work, data, "doctor", sf=sf, transport=kw.get("transport") or link_transport(sf), capsys=capsys)


def test_doctor_all_ok(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    code, out = doctor(work, data, sf, capsys)
    assert code == 0, out
    assert "To fix:" not in out
    assert f"{STAFF_USER}, en_US:en_CA, own User editable, login link ok, sandbox, Manager: manager" in out
    assert f"{MANAGER_USER}, en_US:en_CA, own User editable, login link ok, sandbox" in out
    assert all(not re.search(r"\b(fail|retry)\b", line) for line in out.splitlines())
    assert FRONTDOOR_SECRET not in out and "frontdoor" not in out


def test_doctor_fails_an_org_that_says_it_is_not_a_sandbox(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    code, out = doctor(work, data, sf, capsys, transport=link_transport(sf, sandbox=False))
    assert code == 1
    assert re.search(r"role staff\s+fail\s+Salesforce says this org is https://example.my.salesforce.com, not a "
                     r"sandbox: this tool works only with a Salesforce sandbox", out)
    assert "use a sandbox: run /i18n-setup with the sandbox's URL" in out


def test_doctor_fails_a_config_with_a_production_url(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    path = work / "config" / "run.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("example.sandbox.my", "example.my"), encoding="utf-8")
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and re.search(r"config\s+fail\s+https://example.my.salesforce.com is not a sandbox URL", out)
    assert re.search(r"role staff\s+skip", out)


@pytest.mark.parametrize("make,status,fix_start", [
    (lambda sf: sf.aliases.pop("ts-manager"), "not-logged-in", "setup login --role manager"),
    (lambda sf: sf.aliases.update({"ts-staff": MANAGER_USER}), "wrong-user", "setup login --role staff"),
    (lambda sf: sf.users[STAFF_USER].update(IsActive=False), "inactive", "ask the admin to activate"),
])
def test_doctor_role_statuses_and_their_fixes(work, data, tmp_path, monkeypatch, capsys, make, status, fix_start):
    sf = world(work, data, tmp_path, monkeypatch)
    make(sf)
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and status in out and re.search(rf"^  role \w+: {re.escape(fix_start)}", out, re.M)


def test_doctor_names_the_user_to_log_in_as(work, data, tmp_path, monkeypatch, capsys):
    """Claude tells the person before the browser opens; `never logged in` alone does not say who."""
    sf = world(work, data, tmp_path, monkeypatch)
    sf.aliases = {"ts-staff": MANAGER_USER}
    code, out = doctor(work, data, sf, capsys)
    assert f"role manager: setup login --role manager  (as {MANAGER_USER})" in out
    assert f"role staff: setup login --role staff  (as {STAFF_USER}; log out of Salesforce in the browser first)" in out


def test_doctor_a_dead_refresh_token_asks_for_a_login(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf.query_error = sf_error("SfError", "invalid_grant: expired access/refresh token")
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and "re-login" in out and "setup login --role staff" in out


def test_doctor_network_errors_are_retry_rows_without_waiting(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf.query_error = sf_error("SfError", "getaddrinfo ENOTFOUND example.my.salesforce.com")
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and re.search(r"role staff\s+retry", out)
    assert "run doctor again" in out and "ask the Salesforce admins" not in out
    assert sum(c[:2] == ["data", "query"] for c in sf.calls) == 2  # one query per role: no retries
    assert all(call["timeout"] == setup.DOCTOR_TIMEOUT_S for call in sf.factory_calls)


def test_doctor_leaves_a_language_note_in_place_even_when_the_pair_is_back(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf_auth.write_pending(STAFF_USER, "en_US:en_CA", "fr:fr_CA")
    note = sf_auth.pending_file(STAFF_USER)
    code, out = doctor(work, data, sf, capsys)
    assert code == 0 and note.exists()
    sf.users[STAFF_USER].update(LanguageLocaleKey="fr", LocaleSidKey="fr_CA")
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and "language" in out and "setup language --role staff" in out and note.exists()


def test_doctor_a_note_that_cannot_be_read_gets_the_hand_fix(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf_auth.pending_file(STAFF_USER).parent.mkdir(parents=True)
    sf_auth.pending_file(STAFF_USER).write_text("{broken", encoding="utf-8")
    sf.users[STAFF_USER].update(LanguageLocaleKey="fr", LocaleSidKey="fr_CA")
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and "Settings > Language" in out and "setup language" not in out


def test_doctor_own_user_not_editable(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf.users[STAFF_USER]["editable"] = False
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and "cannot edit its own User record" in out and "ask the Salesforce admins" in out


@pytest.mark.parametrize("status", [400, 403])
def test_doctor_a_refused_login_link_goes_to_the_admins_with_status_and_code_only(work, data, tmp_path, monkeypatch,
                                                                                  capsys, status):
    sf = world(work, data, tmp_path, monkeypatch)
    code, out = doctor(work, data, sf, capsys, transport=link_transport(sf, fail=status))
    assert code == 1 and f"login link refused: HTTP {status} INSUFFICIENT_ACCESS" in out and "ask the Salesforce admins" in out
    assert "stack" not in out and "no\n" not in out


def test_doctor_a_network_error_on_the_login_link_is_retry(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    code, out = doctor(work, data, sf, capsys, transport=link_transport(sf, fail="network"))
    assert code == 1 and re.search(r"role staff\s+retry", out) and "run doctor again" in out


@pytest.mark.parametrize("manager,expect", [(None, "has no Manager"), ("someone@else.com", "not a user of config/run.yaml")])
def test_doctor_the_staff_users_manager_must_be_the_manager_role(work, data, tmp_path, monkeypatch, capsys, manager, expect):
    sf = world(work, data, tmp_path, monkeypatch)
    sf.users[STAFF_USER]["Manager"] = manager
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and expect in out and "ask the Salesforce admins" in out


def test_doctor_skips_the_roles_when_the_cli_is_missing(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, with_cli=False)
    code, out = doctor(work, data, sf, capsys)
    assert code == 1 and re.search(r"sf cli\s+fail", out) and re.search(r"role staff\s+skip", out) and "setup install" in out
    assert sf.calls == []


def test_doctor_with_an_sf_command_override_runs_the_roles(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, with_cli=False)
    path = work / "config" / "run.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "sf_command: [sf]\n", encoding="utf-8")
    code, out = doctor(work, data, sf, capsys)
    assert code == 0 and "override: sf" in out and sf.factory_calls[0]["sf_command"] == ["sf"]


LEAK = f"{LOGIN_ACCESS} https://x.my.salesforce.com/secur/frontdoor.jsp?otp=SECRETOTP"


def test_doctor_and_config_output_is_masked(work, data, tmp_path, monkeypatch, capsys):
    quiet_machine(monkeypatch, tmp_path)
    path = work / "config" / "run.yaml"
    path.parent.mkdir()
    path.write_text(f"instance_url: {LEAK}\nroles: [unclosed {LEAK}", encoding="utf-8")
    code, out = run_setup(work, data, "doctor", capsys=capsys)
    assert re.search(r"config\s+fail.*not valid YAML", out)
    path.write_text(f"instance_url: '{LEAK}'\nroles: {{staff: {{username: a@x.com}}, manager: {{username: b@x.com}}}}",
                    encoding="utf-8")  # parses; the error names the URL, which holds the secrets
    code, out3 = run_setup(work, data, "doctor", capsys=capsys)
    assert re.search(r"config\s+fail.*\[redacted\]", out3)
    code, out2 = run_setup(work, data, *ARGS, capsys=capsys)  # refuses: names the unreadable file
    for text in (out, out2, out3):
        assert LOGIN_ACCESS not in text and "SECRETOTP" not in text and "frontdoor" not in text


def test_a_dead_network_costs_one_transport_call_per_role(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    calls = []
    inner = link_transport(sf, fail="network")

    def counting(request):
        calls.append(request.url)
        return inner(request)

    code, out = doctor(work, data, sf, capsys, transport=counting)
    singleaccess = [u for u in calls if "singleaccess" in u]
    assert code == 1 and len(singleaccess) == 2  # one per role, not three


# -- login --------------------------------------------------------------------------------------------------
def login(work, data, sf, capsys, role="manager", *extra):
    return run_setup(work, data, "login", "--role", role, *extra, sf=sf, capsys=capsys)


def test_login_for_a_role_that_is_ok_does_nothing(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    code, out = login(work, data, sf, capsys)
    assert code == 0 and "already logged in" in out and not any(c[:3] == ["org", "login", "web"] for c in sf.calls)


def test_login_reuses_a_login_under_another_alias_without_a_browser(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(
        logged_in=(STAFF_USER, MANAGER_USER), aliases={"ts-staff": STAFF_USER, "certinia-manager": MANAGER_USER}))
    code, out = login(work, data, sf, capsys)
    assert code == 0 and "reused the login of manager@example.com.test on this laptop" in out
    assert sf.aliases["ts-manager"] == MANAGER_USER and not any(c[:3] == ["org", "login", "web"] for c in sf.calls)
    assert ["alias", "set", f"ts-manager={MANAGER_USER}", "--json"] in sf.calls


def test_login_opens_the_browser_with_the_oauth_timeout_and_the_waiting_runner(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(users=None, logged_in=(), aliases={}, login_as=MANAGER_USER))
    code, out = login(work, data, sf, capsys, "manager", "--browser", "edge")
    assert code == 0 and f"Log in as {MANAGER_USER} in the browser that opens" in out and "log out there" in out
    web = next(c for c in sf.calls if c[:3] == ["org", "login", "web"])
    assert web == ["org", "login", "web", "--instance-url", URL, "--alias", "ts-manager", "--browser", "edge", "--json"]
    waiting = next(c for c in sf.factory_calls if c["extra_env"])
    assert waiting["extra_env"] == {"SF_WEB_OAUTH_SERVER_TIMEOUT": "480000"} and waiting["timeout"] == 530
    assert "within 8 minutes" in out
    assert re.search(r"manager \(ts-manager\): ok: ", out)


def test_login_output_never_holds_a_token_or_a_login_link(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(logged_in=(), aliases={}, login_as=MANAGER_USER))
    code = setup.main(["--project-dir", str(work), "--data-dir", str(data), "login", "--role", "manager"],
                      runner_factory=sf.factory, transport=link_transport(sf))
    seen = capsys.readouterr()  # stdout and stderr both
    out, joined = seen.out, seen.out + seen.err
    assert code == 0 and "Log in as" in out and "ok: " in out  # the capture is not empty
    assert all(secret not in joined for secret in (LOGIN_ACCESS, LOGIN_REFRESH, FRONTDOOR_SECRET, "frontdoor", "5Aep", "00DFAKE"))


def test_login_wrong_user_after_the_browser_says_what_to_do(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(logged_in=(), aliases={}, login_as=STAFF_USER))
    code, out = login(work, data, sf, capsys, "manager")
    assert code == 1 and STAFF_USER in out and "log out of Salesforce in that browser" in out and "--browser" in out
    assert "wrong-user" in out  # the word the skill and the guide go by


def test_login_port_in_use(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(logged_in=(), aliases={}))
    sf.login_error = sf_error("SfError", "listen EADDRINUSE: address already in use :::1717")
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "another Salesforce login is open" in out and "EADDRINUSE" not in out


def test_login_timeout(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(logged_in=(), aliases={}))
    sf.login_error = sf_error("AuthTimeoutError", "The authentication session timed out. Please try again.")
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "no login within 8 minutes; run it again" in out
    # make_runner's own: a CLI that starts or ends slowly is not a person who was late
    sf.login_error = (-1, {"name": "Timeout", "message": "sf did not answer in 530 s (ETIMEDOUT)"})
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "did not end the login in 530 s" in out and "no login within" not in out


def test_login_port_in_use_in_the_words_of_the_pinned_cli(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(logged_in=(), aliases={}))
    sf.login_error = sf_error("PortInUseError", "Cannot start the OAuth redirect server on port 1717.")
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "another Salesforce login is open" in out and "PortInUseError" not in out


def test_the_login_time_is_the_one_the_person_is_told():
    """setup.LOGIN_MINUTES is the number; the skill and the guide repeat it, and the skill's Bash timeout covers the
    whole command (Claude Code allows 600 s at most)."""
    skill = (ROOT / "skills" / "i18n-setup" / "SKILL.md").read_text(encoding="utf-8")
    step = skill.split("- `login --role R`")[1].split("- `language --role R`")[0]
    assert re.findall(r"(\d+) minutes", step) == [str(setup.LOGIN_MINUTES)]
    assert re.findall(r"timeout (\d+) ms", step) == ["600000"] and setup.LOGIN_TOTAL_S < 600
    assert setup.LOGIN_CHECK_S + setup.LOGIN_TIMEOUT_S < setup.LOGIN_TOTAL_S
    guide = (ROOT / "docs" / "getting-started.md").read_text(encoding="utf-8")
    lines = [line for line in re.sub(r"\n +", " ", guide).splitlines() if re.search(r"\blogins?\b", line, re.I)]
    told = [n for line in lines for n in re.findall(r"(\d+) minutes", line)]
    assert told == [str(setup.LOGIN_MINUTES)] * 4


class SlowSf(FakeSf):
    """Every sf call takes `seconds` on a clock of its own (nothing waits), and is cut at its timeout as make_runner
    does; the browser login takes `browser` seconds. `now` is when the last call ended."""

    def __init__(self, monkeypatch, seconds, browser=0, **kwargs):
        super().__init__(**kwargs)
        self.now, self.seconds, self.browser = 0.0, seconds, browser
        monkeypatch.setattr(setup, "time", SimpleNamespace(monotonic=lambda: self.now, sleep=self.wait))

    def wait(self, seconds):
        self.now += seconds

    def factory(self, sf_command, timeout=None, data_dir=None, extra_env=None):
        super().factory(sf_command, timeout, data_dir, extra_env)

        def run(args):
            takes = self.browser if args[:3] == ["org", "login", "web"] else self.seconds
            self.wait(min(takes, timeout))
            if takes > timeout:
                self.calls.append(list(args))
                return -1, {"name": "Timeout", "message": f"sf did not answer in {timeout} s (ETIMEDOUT)"}
            return self.run(args)

        return run


def opened(sf):
    return any(c[:3] == ["org", "login", "web"] for c in sf.calls)


def test_a_slow_login_ends_within_the_skills_timeout_and_says_the_login_is_saved(work, data, tmp_path, monkeypatch, capsys):
    """The worst case: the checks and the browser take all they may, and the check after them gets no answer."""
    sf = world(work, data, tmp_path, monkeypatch, sf=SlowSf(
        monkeypatch, 22, setup.LOGIN_TIMEOUT_S, logged_in=(), aliases={}, login_as=MANAGER_USER))
    code, out = login(work, data, sf, capsys)
    assert opened(sf) and setup.LOGIN_TIMEOUT_S < sf.now <= setup.LOGIN_TOTAL_S
    assert code == 1 and "the login is saved, but its check got no answer" in out and "run setup doctor" in out


@pytest.mark.parametrize("aliases", [{}, {"other": MANAGER_USER}])
def test_a_login_whose_checks_take_too_long_opens_no_browser(work, data, tmp_path, monkeypatch, capsys, aliases):
    """Without a login, and with one under another alias (the check after `alias set` is the slow one)."""
    sf = world(work, data, tmp_path, monkeypatch, sf=SlowSf(
        monkeypatch, 23 if not aliases else 14, logged_in=set(aliases.values()), aliases=aliases, login_as=MANAGER_USER))
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "no browser was opened. Run it again" in out and "Log in as" not in out
    assert not opened(sf) and sf.now <= setup.LOGIN_CHECK_S


def test_a_line_is_out_before_the_command_goes_on():
    """`login` prints, then waits for minutes: a buffered line would show only at the end."""
    code = "import os\nfrom certinia_i18n_explorer import setup\nsetup.say('Log in as'); os._exit(0)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8")
    assert done.returncode == 0 and done.stdout == "Log in as\n"


def test_login_failure_shows_the_masked_first_line_only(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(logged_in=(), aliases={}))
    sf.login_error = sf_error("AuthCodeExchangeError", f"denied {LOGIN_ACCESS} https://x.my.salesforce.com/secur/frontdoor.jsp"
                              "?otp=abc\nsecret stack")
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "login failed: AuthCodeExchangeError: denied" in out
    assert LOGIN_ACCESS not in out and "abc" not in out and "secret stack" not in out


def test_login_does_not_try_to_fix_what_a_login_cannot(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf.users[MANAGER_USER].update(IsActive=False)
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "inactive" in out and not any(c[:3] == ["org", "login", "web"] for c in sf.calls)


def test_login_of_an_unknown_role_or_without_a_config(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    assert login(work, data, sf, capsys, "ghost")[0] == 2
    (work / "config" / "run.yaml").unlink()
    code, out = login(work, data, sf, capsys)
    assert code == 2 and "Run /i18n-setup" in out


def test_login_without_the_cli_says_to_install_it(work, data, tmp_path, monkeypatch, capsys):
    world(work, data, tmp_path, monkeypatch, with_cli=False)
    code = setup.main(["--project-dir", str(work), "--data-dir", str(data), "login", "--role", "staff"])
    assert code == 1 and "/i18n-setup" in capsys.readouterr().out


def test_a_reused_login_that_a_login_cannot_fix_stops_before_the_browser(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch, sf=FakeSf(logged_in=(STAFF_USER, MANAGER_USER),
                                                            aliases={"ts-staff": STAFF_USER}))
    sf.users[MANAGER_USER].update(IsActive=False)
    code, out = login(work, data, sf, capsys)
    assert code == 1 and "inactive" in out and not any(c[:3] == ["org", "login", "web"] for c in sf.calls)


# -- language (it writes through the REST API of the configured sandbox, as a run does) -----------------------
def test_language_puts_the_usual_pair_back_only_after_the_check_says_language(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf_auth.write_pending(STAFF_USER, "en_US:en_CA", "fr:fr_CA")
    sf.users[STAFF_USER].update(LanguageLocaleKey="fr", LocaleSidKey="fr_CA")
    code, out = run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys)
    assert code == 0 and "set back to en_US:en_CA" in out
    assert (sf.users[STAFF_USER]["LanguageLocaleKey"], sf.users[STAFF_USER]["LocaleSidKey"]) == ("en_US", "en_CA")
    assert not sf_auth.pending_file(STAFF_USER).exists()


def test_language_with_a_wrong_user_alias_writes_nothing(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf_auth.write_pending(STAFF_USER, "en_US:en_CA", "fr:fr_CA")
    sf.aliases["ts-staff"] = MANAGER_USER  # the alias is another user
    code, out = run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys)
    assert code == 1 and "wrong-user" in out
    assert sf.rest_updates == [] and sf_auth.pending_file(STAFF_USER).exists()


def test_language_with_nothing_to_fix_is_ok_and_with_an_unknown_pair_writes_nothing(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    assert run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys)[0] == 0
    sf_auth.pending_file(STAFF_USER).parent.mkdir(parents=True)
    sf_auth.pending_file(STAFF_USER).write_text('{"original": "bad value"}', encoding="utf-8")
    sf.users[STAFF_USER].update(LanguageLocaleKey="fr", LocaleSidKey="fr_CA")
    code, out = run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys)
    assert code == 1 and "Settings > Language" in out
    assert sf.rest_updates == [] and sf_auth.pending_file(STAFF_USER).exists()


def language_world(work, data, tmp_path, monkeypatch, **cfg):
    sf = world(work, data, tmp_path, monkeypatch, **cfg)
    sf_auth.write_pending(STAFF_USER, "en_US:en_CA", "fr:fr_CA")
    sf.users[STAFF_USER].update(LanguageLocaleKey="fr", LocaleSidKey="fr_CA")
    return sf


def staff_pair(sf):
    return sf.users[STAFF_USER]["LanguageLocaleKey"], sf.users[STAFF_USER]["LocaleSidKey"]


def test_language_writes_once_through_rest_by_the_users_own_id_and_never_through_the_cli(work, data, tmp_path,
                                                                                         monkeypatch, capsys):
    sf = language_world(work, data, tmp_path, monkeypatch)
    code, out = run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys)
    assert code == 0 and sf.rest_updates == [("ts-staff", {"LanguageLocaleKey": "en_US", "LocaleSidKey": "en_CA"})]
    assert not any(c[:2] == ["data", "update"] for c in sf.calls)  # FakeSf refuses it as well


@pytest.mark.parametrize("override", [False, True])
def test_language_in_an_org_that_is_not_a_sandbox_writes_nothing_and_keeps_the_note(work, data, tmp_path, monkeypatch,
                                                                                    capsys, override):
    """The username matches, but the alias's login is in a production org (or the sf_command's is)."""
    sf = language_world(work, data, tmp_path, monkeypatch, with_cli=not override)
    if override:
        path = work / "config" / "run.yaml"
        path.write_text(path.read_text(encoding="utf-8") + "sf_command: [sf]\n", encoding="utf-8")
    code, out = run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys,
                          transport=link_transport(sf, sandbox=False))
    assert code == 1 and "not a sandbox" in out and "the language note stays" in out
    assert sf.rest_updates == [] and staff_pair(sf) == ("fr", "fr_CA") and sf_auth.pending_file(STAFF_USER).exists()
    assert "00DFAKE" not in out


@pytest.mark.parametrize("patch_fail, pair", [("network", ("fr", "fr_CA")), ("lost", ("en_US", "en_CA"))])
def test_language_whose_write_gets_no_answer_tries_once_and_keeps_the_note(work, data, tmp_path, monkeypatch, capsys,
                                                                           patch_fail, pair):
    sf = language_world(work, data, tmp_path, monkeypatch)
    code, out = run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys,
                          transport=link_transport(sf, patch_fail=patch_fail))
    assert code == 1 and "may or may not have been applied" in out and "the language note stays" in out
    assert len(sf.rest_updates) == 1 and staff_pair(sf) == pair and sf_auth.pending_file(STAFF_USER).exists()
    # run again: the write is made only when the user still has the target; the note goes after the read-back
    code, out = run_setup(work, data, "language", "--role", "staff", sf=sf, capsys=capsys)
    assert code == 0 and staff_pair(sf) == ("en_US", "en_CA") and not sf_auth.pending_file(STAFF_USER).exists()
    assert len(sf.rest_updates) == (2 if patch_fail == "network" else 1)


# -- logout -----------------------------------------------------------------------------------------------------
def test_logout_removes_the_logins_and_says_it_does_not_revoke(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    code, out = run_setup(work, data, "logout", sf=sf, capsys=capsys)
    assert code == 0 and "removed the login of staff@example.com.test from this laptop" in out
    assert "OAuth Connected Apps > Salesforce CLI > Revoke" in out and "does not revoke" in out
    assert sf.aliases == {} and sf.logged_in == set()
    assert ["org", "logout", "--target-org", "ts-staff", "--no-prompt", "--json"] in sf.calls
    code, out = run_setup(work, data, "logout", sf=sf, capsys=capsys)
    assert code == 0 and "was not logged in" in out


def test_logout_one_role(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    run_setup(work, data, "logout", "--role", "manager", sf=sf, capsys=capsys)
    assert sf.aliases == {"ts-staff": STAFF_USER}


def test_logout_refuses_a_role_whose_language_was_not_put_back(work, data, tmp_path, monkeypatch, capsys):
    sf = world(work, data, tmp_path, monkeypatch)
    sf_auth.write_pending(STAFF_USER, "en_US:en_CA", "fr:fr_CA")
    code, out = run_setup(work, data, "logout", sf=sf, capsys=capsys)
    assert code == 1 and "run /i18n-setup first: staff's language was not put back" in out and sf.calls == []


def test_logout_without_the_cli_has_nothing_to_remove(work, data, tmp_path, monkeypatch, capsys):
    world(work, data, tmp_path, monkeypatch, with_cli=False)
    code = setup.main(["--project-dir", str(work), "--data-dir", str(data), "logout"])
    assert code == 0 and "no logins to remove" in capsys.readouterr().out


def test_logout_without_the_cli_fails_when_logins_are_left(work, data, tmp_path, monkeypatch, capsys):
    world(work, data, tmp_path, monkeypatch, with_cli=False)
    sfdx = data / "sf-home" / ".sfdx"
    sfdx.mkdir(parents=True)
    (sfdx / "alias.json").write_text("{}", encoding="utf-8")
    assert setup.main(["--project-dir", str(work), "--data-dir", str(data), "logout"]) == 0
    capsys.readouterr()
    (sfdx / f"{STAFF_USER}.json").write_text("{}", encoding="utf-8")
    code = setup.main(["--project-dir", str(work), "--data-dir", str(data), "logout"])
    assert code == 1 and "run setup install, then logout again" in capsys.readouterr().out


# -- install -----------------------------------------------------------------------------------------------------
def test_install_runs_the_cli_install_and_reports_a_failure(work, data, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(sf_cli, "install", lambda d, out=print: seen.append(d) or out("done"))
    assert run_setup(work, data, "install", capsys=capsys)[0] == 0 and seen == [data]

    def boom(d, out=print):
        raise sf_cli.SfCliError("download failed: offline")

    monkeypatch.setattr(sf_cli, "install", boom)
    code, out = run_setup(work, data, "install", capsys=capsys)
    assert code == 1 and "download failed: offline" in out


@pytest.mark.parametrize("fault", ["download cut short", "target locked"])
def test_install_turns_the_installers_faults_into_a_message(fault, work, data, monkeypatch, capsys):
    real_install = sf_cli.install

    def ok(root, env):
        return 0, "@salesforce/cli/9"

    if fault == "download cut short":  # a chunked body that ends early: http.client.IncompleteRead, not an OSError
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, size):
                raise http.client.IncompleteRead(b"", 50)

        monkeypatch.setattr(sf_cli.urllib.request, "urlopen", lambda url, timeout: Response())
        monkeypatch.setattr(sf_cli, "install", lambda d, out: real_install(d, run_version=ok, out=out))
        expected = "download failed"
    else:
        def fetch(url, dest):
            dest.write_bytes(b"x")
            return sf_cli.ARCHIVE_SHA256

        def denied(src, dst):
            raise PermissionError(13, "Access is denied", str(dst))

        monkeypatch.setattr(sf_cli, "_unpack", lambda archive, dest: unpacked_cli(dest))
        monkeypatch.setattr(sf_cli.os, "replace", denied)
        monkeypatch.setattr(sf_cli, "install", lambda d, out: real_install(d, fetch=fetch, run_version=ok, out=out))
        expected = "Access is denied"
    code, out = run_setup(work, data, "install", capsys=capsys)
    assert code == 1 and "error: " in out and expected in out and "Traceback" not in out
    assert sf_cli.cli_root(data) is None and sorted(p.name for p in (data / "sf").iterdir()) == ["install.lock"]


def test_without_a_data_folder_the_commands_that_need_it_say_so(work, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "empty"))
    code = setup.main(["--project-dir", str(work), "install"])
    assert code == 1 and "no plugin data folder found" in capsys.readouterr().out


# -- arguments and the module entry ------------------------------------------------------------------------------
def test_help_and_bad_arguments_exit_2(work):
    with pytest.raises(SystemExit) as info:
        setup.main(["--project-dir", str(work), "login"])
    assert info.value.code == 2
    with pytest.raises(SystemExit) as info:
        setup.main(["--project-dir", str(work), "login", "--role", "staff", "--browser", "netscape"])
    assert info.value.code == 2


def test_the_module_runs_as_python_m(work, data):
    done = subprocess.run([sys.executable, "-P", "-m", "certinia_i18n_explorer.setup", "--project-dir", str(work),
                           "--data-dir", str(data), "settings"], capture_output=True, encoding="utf-8")
    assert done.returncode == 0 and "Working folder:" in done.stdout and settings_file(work).is_file()
