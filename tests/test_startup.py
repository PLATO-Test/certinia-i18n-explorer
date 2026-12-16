"""The server's startup markers (startup.py) and its first answers: it marks its start and its first tool list,
and answers before it loads Playwright or jsonschema. The hook's side: test_sync_venv.py."""

import json
import os
import queue
import subprocess
import sys
import threading

from certinia_i18n_explorer import startup
from certinia_i18n_explorer.server import Explorer

SESSION = "0b6f4c1e-7d2a-4c55-9e1a-2f3b4c5d6e7f"
READ_TIMEOUT_S = 30  # a server that hangs fails the test instead of hanging the run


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
