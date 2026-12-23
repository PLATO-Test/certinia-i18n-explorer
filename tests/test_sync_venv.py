"""The SessionStart hook (hooks/sync_venv.py): what hooks.json runs, the uv sync of the server's environment and its
retries, and the wait for this session's server (the markers it shares with startup.py)."""

import importlib.util
import json
import os
import subprocess
import threading
import time
import tomllib
from pathlib import Path

import pytest

from helpers import ROOT, load_sync_venv
from certinia_i18n_explorer import launcher, startup

PYTHON = "3.14"  # what the hook and the launcher ask uv for: requires-python
HOOK_COMMAND = ("$ErrorActionPreference = 'Stop'; $env:UV_PYTHON_INSTALL_DIR = Join-Path $env:CLAUDE_PLUGIN_DATA 'python'; "
                "uv run --quiet --no-project {python} (Join-Path $env:CLAUDE_PLUGIN_ROOT 'hooks\\sync_venv.py'); "
                "exit $LASTEXITCODE")
SESSION = "0b6f4c1e-7d2a-4c55-9e1a-2f3b4c5d6e7f"


def test_session_start_hook_syncs_the_servers_environment(monkeypatch):
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    (entry,) = hooks["SessionStart"]
    assert set(entry["matcher"].split("|")) == {"startup", "resume"}
    (hook,) = entry["hooks"]
    # one Python for the hook and the launcher: a clean machine downloads it once
    python = ["--python", PYTHON]
    # Through PowerShell (a hook has no env field): uv's Python goes into the data folder, set before uv picks the
    # Python that runs the hook. Paths from the exported variables (no quoting), no double quote in the argument
    # (spawned with \" escapes), and a missing uv must fail the hook ('Stop'), not exit 0.
    assert [hook["command"], *hook["args"][:-1]] == ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                                                     "-Command"]
    assert hook["args"][-1] == HOOK_COMMAND.format(python=" ".join(python))
    assert '"' not in hook["args"][-1]
    assert hook["timeout"] > 600  # seconds; a first start downloads Python, packages and Chromium
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["requires-python"] == f">={PYTHON},<3.{int(PYTHON.split('.')[1]) + 1}"

    sync_venv = load_sync_venv(monkeypatch)
    server = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["explorer"]
    # the launcher: standard library only, run as a file with -I (nothing from the working folder)
    launcher_file = "server/certinia_i18n_explorer/launcher.py"
    assert [server["command"], *server["args"]] == ["uv", "run", "--quiet", "--no-project", *python, "python", "-I",
                                                    f"${{CLAUDE_PLUGIN_ROOT}}/{launcher_file}"]
    assert (ROOT / launcher_file).resolve() == Path(launcher.__file__).resolve()
    assert launcher.ROOT == ROOT
    # its child, the real server: `python -m`, not a console-script launcher: Windows cannot replace a
    # running .exe, so an update would fail while another session runs the server. -P: the user's
    # project folder (the working directory) must not shadow the server's imports.
    child = launcher.child_command(Path("${CLAUDE_PLUGIN_ROOT}"))
    start = ["python", "-P", "-m", "certinia_i18n_explorer"]
    assert child[:2] == ["uv", "run"] and child[-len(start):] == start
    assert importlib.util.find_spec("certinia_i18n_explorer.__main__") is not None
    assert "scripts" not in project
    # same project options as the server's `uv run`, and the same environment
    assert sync_venv.command("${CLAUDE_PLUGIN_ROOT}") == ["uv", "sync", *child[2:-len(start)]]
    assert sync_venv.warm_up("${CLAUDE_PLUGIN_ROOT}")[-3:] == [
        "-P", "-c", "import certinia_i18n_explorer.server, playwright.async_api, jsonschema"]
    assert sync_venv.environment("${CLAUDE_PLUGIN_DATA}") == str(Path(server["env"]["UV_PROJECT_ENVIRONMENT"]))
    # the server's own `uv run` picks its Python before any plugin code runs: the same folders in .mcp.json
    for name, folder in sync_venv.tool_folders("${CLAUDE_PLUGIN_DATA}").items():
        assert str(Path(server["env"][name])) == folder
    assert f"Join-Path $env:CLAUDE_PLUGIN_DATA '{sync_venv.PYTHON_DIR}'" in hook["args"][-1]
    assert server["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


def test_session_start_hook_warms_the_server_once_per_lock_file(monkeypatch, tmp_path):
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    sync_venv = load_sync_venv(monkeypatch)
    (tmp_path / "uv.lock").write_text("lock 1", encoding="utf-8")
    (tmp_path / "data" / "venv").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    calls = []

    def run(args, env, **kwargs):
        if args != sync and "--compile-bytecode" not in args:
            assert kwargs.get("stdout") == subprocess.DEVNULL
        calls.append((args, env.get("PYTHONDONTWRITEBYTECODE")))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(sync_venv.subprocess, "run", run)
    sync = sync_venv.command(str(tmp_path))
    first = [([*sync, "--compile-bytecode"], None), (sync_venv.install_browser(str(tmp_path)), "1"),
             (sync_venv.warm_up(str(tmp_path)), "1")]

    assert sync_venv.main() == 0  # new environment: compile, install the browser, import
    assert calls == first
    calls.clear()
    assert sync_venv.main() == 0  # same uv.lock: only the no-op sync
    assert calls == [(sync, None)]
    calls.clear()
    (tmp_path / "uv.lock").write_text("lock 2", encoding="utf-8")
    assert sync_venv.main() == 0  # an update: all again
    assert calls == first


def test_session_start_hook_keeps_python_and_chromium_in_the_data_folder(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    (tmp_path / "uv.lock").write_text("lock", encoding="utf-8")
    (tmp_path / "data" / "venv").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "elsewhere"))  # the user's own: overridden
    monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(tmp_path / "elsewhere"))
    seen = []
    monkeypatch.setattr(sync_venv.subprocess, "run", lambda args, env, **kw: seen.append(
        (env["UV_PYTHON_INSTALL_DIR"], env["PLAYWRIGHT_BROWSERS_PATH"])) or subprocess.CompletedProcess(args, 0))
    assert sync_venv.main() == 0
    assert seen == [(str(tmp_path / "data" / "python"), str(tmp_path / "data" / "ms-playwright"))] * 3


@pytest.mark.skipif(os.name != "nt", reason="the hook runs Windows PowerShell")
def test_the_hooks_powershell_line_sets_the_folder_and_passes_uvs_exit_code(tmp_path):
    """The command as hooks.json gives it, with a stand-in uv: the folder reaches uv, a path with a space and an
    apostrophe needs no quoting, uv's exit code is the hook's, and a missing uv fails the hook."""
    hook = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["SessionStart"][0]["hooks"][0]
    data, root, bin_dir = tmp_path / "data d'x", tmp_path / "root r", tmp_path / "bin"
    for folder in (data, root, bin_dir):
        folder.mkdir()
    (bin_dir / "uv.cmd").write_text('@echo %UV_PYTHON_INSTALL_DIR%>"%~dp0seen.txt"\r\n@echo %*>>"%~dp0seen.txt"\r\n'
                                    "@exit /b 3\r\n", encoding="utf-8")
    system = Path(os.environ["SystemRoot"]) / "System32"
    base = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    base.update(CLAUDE_PLUGIN_DATA=str(data), CLAUDE_PLUGIN_ROOT=str(root))
    path = os.pathsep.join([str(system), str(system / "WindowsPowerShell" / "v1.0")])

    def run(extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([hook["command"], *hook["args"]], env=dict(base, PATH=os.pathsep.join([extra, path])),
                              capture_output=True, encoding="utf-8", timeout=60)

    done = run(str(bin_dir))
    assert done.returncode == 3 and done.stdout == ""
    folder, args = (bin_dir / "seen.txt").read_text(encoding="utf-8").splitlines()
    assert folder == str(data / "python")
    assert args.startswith("run --quiet --no-project --python 3.14 ") and str(root / "hooks" / "sync_venv.py") in args
    assert run(str(tmp_path / "empty")).returncode == 1  # no uv on PATH (just installed, PATH not refreshed)


def test_session_start_hook_raises_uvs_read_timeout_unless_set(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    (tmp_path / "uv.lock").write_text("lock", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    seen = []
    monkeypatch.setattr(sync_venv.subprocess, "run",
                        lambda args, env, **kw: seen.append(env["UV_HTTP_TIMEOUT"]) or subprocess.CompletedProcess(args, 1))
    monkeypatch.delenv("UV_HTTP_TIMEOUT", raising=False)
    sync_venv.main()
    monkeypatch.setenv("UV_HTTP_TIMEOUT", "45")
    sync_venv.main()
    assert seen == [sync_venv.UV_HTTP_TIMEOUT, "45"]


def test_session_start_hook_retries_after_a_failed_step(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    (tmp_path / "uv.lock").write_text("lock", encoding="utf-8")
    (tmp_path / "data" / "venv").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "data"))
    calls = []

    def run(args, env, **kwargs):  # the browser download fails, everything else works
        calls.append(args)
        return subprocess.CompletedProcess(args, 1 if args == sync_venv.install_browser(str(tmp_path)) else 0)

    monkeypatch.setattr(sync_venv.subprocess, "run", run)
    assert sync_venv.main() == 1
    assert sync_venv.warm_up(str(tmp_path)) not in calls
    assert not (tmp_path / "data" / "venv" / sync_venv.STAMP).exists()
    # the browser's install command is the Playwright CLI of the locked version
    assert sync_venv.install_browser("root")[-4:] == ["playwright", "install", "--no-shell", "chromium"]


def fast(sync_venv, monkeypatch, start=0.3, ready=1.0):
    monkeypatch.setattr(sync_venv, "WAIT_FOR_START", start)
    monkeypatch.setattr(sync_venv, "WAIT_FOR_READY", ready)
    monkeypatch.setattr(sync_venv, "GRACE", 0.0)
    monkeypatch.setattr(sync_venv, "POLL", 0.02)


def test_hook_and_server_name_the_markers_alike(monkeypatch):
    sync_venv = load_sync_venv(monkeypatch)
    assert (sync_venv.READY_DIR, sync_venv.STARTING, sync_venv.READY) == (
        startup.READY_DIR, startup.STARTING, startup.READY)
    assert sync_venv.SESSION_ID.pattern == startup.SESSION_ID.pattern


def test_hook_waits_only_after_a_successful_sync(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    waits = []
    monkeypatch.setattr(sync_venv, "wait_for_server", lambda *args: waits.append(args) or True)
    monkeypatch.setattr(sync_venv, "main", lambda: 0)
    assert sync_venv.run() == 0
    (ready_dir, session, since), = waits
    assert (ready_dir, session) == (tmp_path / "ready", SESSION) and since <= time.time()
    monkeypatch.setattr(sync_venv, "main", lambda: 1)  # no environment, so no server is coming
    assert sync_venv.run() == 1
    assert len(waits) == 1


def test_hook_returns_once_the_server_is_ready(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch, start=0.3, ready=5.0)
    (tmp_path / f"{SESSION}.starting").write_text("1")
    started = time.monotonic()  # before the timer: the lower bound below must not depend on scheduling
    threading.Timer(0.4, (tmp_path / f"{SESSION}.ready").write_text, ["1"]).start()
    assert sync_venv.wait_for_server(tmp_path, SESSION, time.time())
    assert 0.35 < time.monotonic() - started < 3  # past WAIT_FOR_START: a started server is waited for


def test_hook_stops_waiting_when_no_server_started(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch, start=0.2, ready=5.0)
    started = time.monotonic()
    assert not sync_venv.wait_for_server(tmp_path / "ready", SESSION, time.time())  # the folder may not exist
    assert time.monotonic() - started < 2


def test_hook_stops_waiting_for_a_server_that_never_gets_ready(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch, start=0.1, ready=0.5)
    (tmp_path / f"{SESSION}.starting").write_text("1")
    started = time.monotonic()
    assert not sync_venv.wait_for_server(tmp_path, SESSION, time.time())
    assert 0.45 < time.monotonic() - started < 3


def test_hook_takes_a_marker_of_another_session_only_from_this_start(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch)
    since = time.time()
    other = tmp_path / "1a2b3c4d-0000-4000-8000-000000000000.ready"  # --continue: the startup ID
    other.write_text("1")
    os.utime(other, (since - 60, since - 60))  # an earlier session's server, still running
    assert not sync_venv.wait_for_server(tmp_path, SESSION, since)
    os.utime(other, (since - 1, since - 1))  # started with this session, under another ID
    assert sync_venv.wait_for_server(tmp_path, SESSION, since)


def test_hook_ignores_other_sessions_once_its_own_server_started(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch, start=0.1, ready=0.5)
    since = time.time()
    (tmp_path / f"{SESSION}.starting").write_text("1")
    (tmp_path / "1a2b3c4d-0000-4000-8000-000000000000.ready").write_text("1")  # a session started together
    assert not sync_venv.wait_for_server(tmp_path, SESSION, since)
    (tmp_path / f"{SESSION}.ready").write_text("1")
    assert sync_venv.wait_for_server(tmp_path, SESSION, since)


def age(path, seconds_before):
    path.write_text("1")
    os.utime(path, (seconds_before,) * 2)
    return path


def test_hook_ignores_its_own_markers_left_by_a_killed_server(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch, start=0.3, ready=5.0)
    since = time.time()
    starting, ready = tmp_path / f"{SESSION}.starting", tmp_path / f"{SESSION}.ready"
    age(starting, since - 60)  # claude --resume: the killed server's markers, same session ID
    age(ready, since - 60)
    started = time.monotonic()
    assert not sync_venv.wait_for_server(tmp_path, SESSION, since)  # no new server: not released by the old one
    assert 0.25 < time.monotonic() - started < 3
    starting.write_text("1")  # the new server starts, and gets ready later
    started = time.monotonic()
    threading.Timer(0.4, ready.write_text, ["1"]).start()
    assert sync_venv.wait_for_server(tmp_path, SESSION, since)
    assert 0.35 < time.monotonic() - started < 3


def test_hook_takes_its_own_markers_written_just_before_it_started(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch, start=0.1, ready=5.0)
    since = time.time()
    age(tmp_path / f"{SESSION}.starting", since - 2)  # the server starts in parallel and may mark first
    age(tmp_path / f"{SESSION}.ready", since - 1)
    started = time.monotonic()
    assert sync_venv.wait_for_server(tmp_path, SESSION, since)
    assert time.monotonic() - started < 2


def test_hook_ignores_its_own_ready_older_than_its_start(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch, start=0.1, ready=0.5)
    since = time.time()
    age(tmp_path / f"{SESSION}.ready", since - 2)  # a server killed just before the resume
    age(tmp_path / f"{SESSION}.starting", since - 1)  # the new server, not ready yet
    assert not sync_venv.wait_for_server(tmp_path, SESSION, since)


def test_hook_counts_markers_from_its_start_less_the_margin(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    since, marker = 1_800_000_000, tmp_path / f"{SESSION}.ready"
    age(marker, since - sync_venv.SAME_START)
    assert sync_venv.written_since(marker, since) == since - sync_venv.SAME_START
    age(marker, since - sync_venv.SAME_START - 0.5)
    assert sync_venv.written_since(marker, since) is None
    assert sync_venv.written_since(tmp_path / "missing.ready", since) is None


def test_hook_takes_another_sessions_marker_past_its_own_stale_start(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    fast(sync_venv, monkeypatch)
    since = time.time()
    age(tmp_path / f"{SESSION}.starting", since - 60)  # left by a killed server
    age(tmp_path / "1a2b3c4d-0000-4000-8000-000000000000.ready", since - 1)  # --continue: the startup ID
    assert sync_venv.wait_for_server(tmp_path, SESSION, since)


def test_hook_removes_stale_markers(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    old, new = tmp_path / "a.ready", tmp_path / f"{SESSION}.ready"
    for path in (old, new):
        path.write_text("1")
    os.utime(old, (time.time() - 2 * sync_venv.STALE,) * 2)
    fast(sync_venv, monkeypatch)
    assert sync_venv.wait_for_server(tmp_path, SESSION, time.time())
    assert not old.exists() and new.exists()
