"""The launcher answers Claude Code at once and hands over to the real server (a fake one here)."""

import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from certinia_i18n_explorer import launcher, launcher_data

PACKAGE = Path(launcher.__file__).parent
DATA = json.loads(launcher.DATA_FILE.read_text(encoding="utf-8"))
META = {"_meta": launcher_data.META}
READ_TIMEOUT_S = 15

# The real server's stand-in: starts after DELAY s, logs every line it gets, answers every request with its
# method, exits with CODE at the end of its stdin or on an "exit" request (or at once when EXIT is set). With
# FAIL_ONCE (a file path), the first start exits with 9.
FAKE_SERVER = """
import json, os, sys, time
delay, code, log, exit_at_once = float(sys.argv[1]), int(sys.argv[2]), sys.argv[3], sys.argv[4] == "1"
fail_once = sys.argv[5]
time.sleep(delay)
if fail_once != "-" and not os.path.exists(fail_once):
    open(fail_once, "w").close()
    sys.exit(9)
if exit_at_once:
    sys.exit(code)
for line in sys.stdin.buffer:
    with open(log, "a", encoding="utf-8") as f:
        f.write(line.decode())
    msg = json.loads(line)
    if "id" in msg and "method" in msg:
        answer = {"jsonrpc": "2.0", "id": msg["id"], "result": {"from": "child", "method": msg["method"]}}
        sys.stdout.buffer.write(json.dumps(answer).encode() + b"\\n")
        sys.stdout.buffer.flush()
    if msg.get("method") == "exit":
        break
with open(log, "a", encoding="utf-8") as f:
    f.write("closed\\n")
sys.exit(code)
"""


INITIALIZE = {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}


class Client:
    def __init__(self, tmp_path: Path, delay: float = 0.0, code: int = 0, exit_at_once: bool = False,
                 wait: float = 60.0, child: list[str] | None = None, fail_once: bool = False) -> None:
        script = tmp_path / "fake_server.py"
        script.write_text(FAKE_SERVER, encoding="utf-8")
        self.log = tmp_path / "child.log"
        if child is None:
            child = [sys.executable, "-I", str(script), str(delay), str(code), str(self.log),
                     "1" if exit_at_once else "0", str(tmp_path / "failed-once") if fail_once else "-"]
        run = (f"import sys; sys.path.insert(0, {str(PACKAGE)!r}); import launcher; "
               f"launcher.main(child={child!r}, wait={wait!r})")
        self.proc = subprocess.Popen([sys.executable, "-I", "-c", run], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE)
        self.lines: queue.Queue[bytes] = queue.Queue()
        self.reader = threading.Thread(target=lambda: [self.lines.put(x) for x in self.proc.stdout], daemon=True)
        self.reader.start()

    def send(self, id_, method: str, params: dict | None = None) -> None:
        msg = {"jsonrpc": "2.0", "method": method, "params": params if params is not None else dict(META)}
        if id_ is not None:
            msg["id"] = id_
        self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
        self.proc.stdin.flush()

    def read(self, timeout: float = READ_TIMEOUT_S) -> dict:
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f"no answer within {timeout} s") from None
        assert line.endswith(b"\n")  # the real server writes \r\n on Windows; passed through as it is
        return json.loads(line)

    def child_lines(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def close(self) -> int:
        # EOF lets the launcher close its own child, even when the test only needed an early reply.
        try:
            self.proc.stdin.close()
            return self.proc.wait(READ_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            raise
        finally:
            self.reader.join(READ_TIMEOUT_S)
            self.proc.stdout.close()


@pytest.fixture
def clients():
    made: list[Client] = []
    yield made
    for client in made:
        client.close()


def text(answer: dict) -> str:
    (block,) = answer["result"]["content"]
    return block["text"]


def test_answers_discover_and_tools_list_at_once_while_the_server_starts(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=5))
    started = time.monotonic()
    client.send("d", "server/discover")
    client.send(1, "tools/list")
    discover, tools = client.read(), client.read()
    assert time.monotonic() - started < 3
    assert (discover["id"], discover["result"]) == ("d", DATA["discover"])
    assert (tools["id"], tools["result"]) == (1, DATA["tools_list"])
    assert [t["name"] for t in tools["result"]["tools"]][0] == "start_run"


def test_a_tool_call_while_preparing_gets_the_text_and_never_runs_later(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=2, wait=0.3))
    client.send(7, "tools/call", {"name": "start_run", "arguments": {}, **META})
    answer = client.read()
    assert answer["id"] == 7 and answer["result"]["isError"] is True
    assert text(answer) == DATA["texts"]["preparing"]
    assert answer["result"]["resultType"] == DATA["call_result"]["resultType"]
    client.send(8, "ping", {})  # forwarded; its answer shows the child is up
    assert client.read()["result"] == {"from": "child", "method": "ping"}
    assert all('"tools/call"' not in line for line in client.child_lines())


def test_hands_over_once_the_server_answers(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=1))
    client.send(1, "tools/list")  # answered here, and forwarded: the real server marks its .ready on it
    assert client.read()["result"] == DATA["tools_list"]
    client.send(2, "tools/call", {"name": "start_run", "arguments": {}, **META})  # held until the child is up
    assert client.read()["result"] == {"from": "child", "method": "tools/call"}
    client.send(3, "tools/list")
    assert client.read()["result"] == {"from": "child", "method": "tools/list"}  # the child's duplicate of 1 dropped
    assert client.close() == 0
    assert [json.loads(x).get("id") for x in client.child_lines()[:-1]] == [1, 2, 3]
    assert client.child_lines()[-1] == "closed"  # stdin closed and waited for, not killed


def test_an_old_client_handshake_goes_to_the_server(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=0.5))
    client.send(0, "initialize", INITIALIZE)
    client.send(1, "tools/list", {})  # no _meta: not answered here
    assert [client.read()["result"]["from"] for _ in range(2)] == ["child", "child"]


def test_a_server_that_did_not_start_is_reported_and_the_tools_stay_listed(tmp_path, clients):
    clients.append(client := Client(tmp_path, code=3, exit_at_once=True))
    time.sleep(1.0)
    client.send(1, "tools/list")
    assert client.read()["result"] == DATA["tools_list"]
    client.send(2, "tools/call", {"name": "start_run", "arguments": {}, **META})
    assert text(client.read()) == DATA["texts"]["not_started"].format(code=3)
    client.send(3, "ping", {})
    assert DATA["texts"]["not_started"].format(code=3) == client.read()["error"]["message"]
    assert client.close() == 3


def test_a_held_call_is_answered_when_the_server_dies_first(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=0.5, code=4, exit_at_once=True))
    client.send(1, "tools/call", {"name": "start_run", "arguments": {}, **META})
    assert text(client.read()) == DATA["texts"]["not_started"].format(code=4)


def test_the_launcher_ends_with_the_server(tmp_path, clients):
    clients.append(client := Client(tmp_path, code=5))
    client.send(1, "exit", {})
    assert client.read()["result"]["method"] == "exit"
    assert client.proc.wait(READ_TIMEOUT_S) == 5


def test_a_late_initialize_is_refused_at_once_as_the_server_would(tmp_path, clients):
    # Python still downloading: Claude Code's discover probe timed out, it falls back to initialize
    clients.append(client := Client(tmp_path, delay=5))
    client.send("probe", "server/discover")
    client.send(0, "initialize", dict(INITIALIZE, protocolVersion="2025-06-18"))
    assert client.read()["id"] == "probe"
    refused = client.read()
    assert refused["id"] == 0 and refused["error"]["code"] == DATA["initialize_refused"]["code"]
    assert refused["error"]["data"]["requested"] == "2025-06-18"
    client.send("again", "server/discover")
    assert client.read(timeout=2)["result"] == DATA["discover"]


def test_a_cancelled_held_call_is_never_run(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=1))
    client.send(1, "tools/call", {"name": "start_run", "arguments": {}, **META})
    client.send(None, "notifications/cancelled", {"requestId": 1, "reason": "user"})
    client.send(2, "ping", {})
    assert client.read()["id"] == 2  # no answer to 1, neither the child's nor the "preparing" text
    with pytest.raises(AssertionError):
        client.read(timeout=0.5)
    assert all('"tools/call"' not in line and "cancelled" not in line for line in client.child_lines())


def test_a_server_still_starting_is_ended_when_the_client_leaves(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=60))
    client.send(1, "tools/list")
    client.read()
    started = time.monotonic()
    client.close()
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("modern", [True, False, "call first"])
def test_the_real_server_behind_the_launcher(tmp_path, clients, modern):
    env_child = [sys.executable, "-P", "-m", "certinia_i18n_explorer"]
    clients.append(client := Client(tmp_path, child=env_child))
    if modern == "call first":  # a client that calls before anything else: the launcher must still hand over
        client.send(2, "tools/call", {"name": "finish", "arguments": {"summary": "x"}, **META})
        assert text(client.read(timeout=60)).startswith("error: no run in progress")
    elif modern:
        client.send("probe", "server/discover")
        client.send(0, "initialize", INITIALIZE)  # refused here, and by the server: its answer is dropped
        client.send(1, "tools/list")
        answers = [client.read() for _ in range(3)]
        assert [a["id"] for a in answers] == ["probe", 0, 1]
        assert answers[1]["error"] == DATA["initialize_refused"]
        client.send(2, "tools/call", {"name": "finish", "arguments": {"summary": "x"}, **META})
        assert text(client.read(timeout=60)).startswith("error: no run in progress")
    else:
        client.send(0, "initialize", INITIALIZE)
        assert client.read(timeout=60)["result"]["serverInfo"]["name"] == "explorer"
        client.send(None, "notifications/initialized", {})
        client.send(1, "tools/list", {})
        names = [t["name"] for t in client.read()["result"]["tools"]]
        assert names == [t["name"] for t in DATA["tools_list"]["tools"]]
    with pytest.raises(AssertionError):
        client.read(timeout=0.5)  # no duplicate answers
    assert client.close() == 0


def test_a_failed_start_is_tried_again_on_the_next_call(tmp_path, clients):
    clients.append(client := Client(tmp_path, fail_once=True))
    client.send(1, "tools/call", {"name": "start_run", "arguments": {}, **META})
    assert text(client.read()) == DATA["texts"]["not_started"].format(code=9)
    client.send(2, "tools/call", {"name": "start_run", "arguments": {}, **META})  # a new child, which starts
    assert client.read()["result"] == {"from": "child", "method": "tools/call"}


def test_a_full_pipe_to_a_starting_server_blocks_nothing(tmp_path, clients):
    clients.append(client := Client(tmp_path, delay=60, wait=0.5))  # the child reads nothing for a minute
    client.send(None, "notifications/message", {"data": "x" * 4_000_000})  # far more than a pipe holds
    client.send(1, "tools/call", {"name": "start_run", "arguments": {}, **META})
    assert text(client.read(timeout=5)) == DATA["texts"]["preparing"]
    started = time.monotonic()
    client.close()
    assert time.monotonic() - started < 5


def test_a_windows_crash_status_ends_the_launcher_with_it(tmp_path, clients):
    clients.append(client := Client(tmp_path, code=-1073741819))  # 0xC0000005 on Windows
    client.send(1, "exit", {})
    client.read()
    assert client.proc.wait(READ_TIMEOUT_S) & 0xFFFFFFFF == 0xC0000005


def test_the_captured_answers_are_the_servers_own():
    assert launcher_data.text(launcher_data.build()) == launcher.DATA_FILE.read_text(encoding="utf-8")
