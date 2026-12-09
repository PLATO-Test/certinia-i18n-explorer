"""The SessionStart hook waits for this session's server; the server answers before its heavy imports."""

import json
import os
import queue
import subprocess
import sys
import threading
import time

from helpers import load_sync_venv
from certinia_i18n_explorer import startup
from certinia_i18n_explorer.server import Explorer

SESSION = "0b6f4c1e-7d2a-4c55-9e1a-2f3b4c5d6e7f"
READ_TIMEOUT_S = 30  # a server that hangs fails the test instead of hanging the run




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
    threading.Timer(0.4, (tmp_path / f"{SESSION}.ready").write_text, ["1"]).start()
    started = time.monotonic()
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


def test_hook_removes_stale_markers(monkeypatch, tmp_path):
    sync_venv = load_sync_venv(monkeypatch)
    old, new = tmp_path / "a.ready", tmp_path / "b.starting"
    for path in (old, new):
        path.write_text("1")
    os.utime(old, (time.time() - 2 * sync_venv.STALE,) * 2)
    sync_venv.remove_stale(tmp_path, time.time())
    assert not old.exists() and new.exists()


def test_marker_needs_a_plugin_session(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_PLUGIN_DATA", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    assert startup.marker(startup.READY) is None
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "../escape")
    assert startup.marker(startup.READY) is None
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    assert startup.marker(startup.READY) == tmp_path / "ready" / f"{SESSION}.ready"


def test_server_marks_its_start_and_its_first_tool_list(tmp_path):
    env = dict(os.environ, CLAUDE_PLUGIN_DATA=str(tmp_path), CLAUDE_CODE_SESSION_ID=SESSION,
               I18N_EXPLORER_PROJECT_DIR=str(tmp_path), PYTHONDONTWRITEBYTECODE="1")
    ready_dir = tmp_path / "ready"
    proc = subprocess.Popen([sys.executable, "-P", "-m", "certinia_i18n_explorer"], env=env, cwd=tmp_path,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    lines: queue.Queue[str] = queue.Queue()  # a reader thread: a pipe cannot be waited on with a timeout on Windows
    threading.Thread(target=lambda: [lines.put(line) for line in proc.stdout], daemon=True).start()

    def request(id_: int, method: str, params: dict) -> dict:
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        try:
            return json.loads(lines.get(timeout=READ_TIMEOUT_S))
        except queue.Empty:
            raise AssertionError(f"the server did not answer {method} within {READ_TIMEOUT_S} s") from None

    try:
        init = request(1, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                         "clientInfo": {"name": "test", "version": "0"}})
        assert init["result"]["serverInfo"]["name"] == "explorer"
        assert (ready_dir / f"{SESSION}.starting").is_file()
        assert not (ready_dir / f"{SESSION}.ready").exists()
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        tools = request(2, "tools/list", {})
        assert [t["name"] for t in tools["result"]["tools"]] == [t.name for t in Explorer().tools()]
        assert (ready_dir / f"{SESSION}.ready").is_file()
    finally:
        proc.stdin.close()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise
    assert list(ready_dir.iterdir()) == []  # removed on exit


def test_server_answers_before_it_loads_playwright_or_jsonschema():
    code = "import sys, certinia_i18n_explorer.server; print(sorted({'playwright', 'jsonschema'} & set(sys.modules)))"
    out = subprocess.run([sys.executable, "-P", "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
