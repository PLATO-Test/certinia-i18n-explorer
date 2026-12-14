"""How .mcp.json starts the server: answer Claude Code at once, then hand over to the real server.

On a first start uv still has to install the server's packages (and the SessionStart hook
Chromium) when Claude Code's 30 s connection timeout ends. This launcher needs only a Python:
it starts the real server (today's `uv run --locked ... -m certinia_i18n_explorer`) as a child
at once and, until the child answers, replies to `server/discover` and `tools/list` itself
from launcher.json (the real server's own answers, captured by launcher_data.py).

- Every client line goes to the child as it comes, except a `tools/call`: one that arrives
  before the child is ready waits for it (WAIT seconds), then gets the "preparing" text and is
  never forwarded (a late start_run must not run behind the agent's back); a cancellation of a
  held call drops it. The child's answer to a request the launcher has already answered is dropped.
- The client's first request decides the protocol era for the child, as in mcp's runner. When
  Python itself is still downloading, Claude Code's `server/discover` probe times out and it falls
  back to `initialize`, which the child, already serving the stateless protocol, will refuse:
  the launcher gives the same refusal at once, and Claude Code asks `server/discover` again.
- The child's first output line makes it ready; from then on lines pass through as they are.
  The child decides the protocol era from the client's own first request, and writes the
  startup markers itself (startup.py), so the SessionStart hook still waits for the real server.
- The child exits: the launcher exits too. Before it was ready, it does not: tool calls get the
  "did not start" text, the tools stay listed, and in the stateless era the next tool call starts a
  new child. The client
  closes stdin: a ready child gets its stdin closed and is waited for, never killed (its `finally`
  restores the language); one that is not ready yet (uv still installing, no run possible) is ended
  at once, as a tree (Child.kill_tree).

Standard library only, run as a file with `python -I`: it imports nothing from the package.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO

DATA_FILE = Path(__file__).with_name("launcher.json")
ROOT = Path(__file__).resolve().parents[2]  # the plugin folder: server/certinia_i18n_explorer/launcher.py
WAIT = 60.0  # seconds a tool call waits for the child before it gets the "preparing" text
META_VERSION = "io.modelcontextprotocol/protocolVersion"
LOCAL = {"server/discover": "discover", "tools/list": "tools_list"}
CANCELLED = "notifications/cancelled"
PROBE_ID = "certinia-i18n-explorer-launcher-probe"


def child_command(root: Path = ROOT) -> list[str]:
    """The real server, started as .mcp.json started it before 0.18.3."""
    return ["uv", "run", "--quiet", "--project", str(root), "--locked", "--no-dev",
            "python", "-P", "-m", "certinia_i18n_explorer"]


def _key(request_id: Any) -> str:
    return json.dumps(request_id)


def _status(code: int) -> int:
    """A Windows exit status such as 0xC0000005 as the signed int os._exit takes."""
    return code - 2**32 if code >= 2**31 else code


class Child:
    """The real server: one writer thread owns its stdin, in the order lines were queued."""

    def __init__(self, command: list[str]) -> None:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=flags)
        self.lines: queue.Queue[bytes | None] = queue.Queue()
        threading.Thread(target=self._write, daemon=True).start()

    def send(self, line: bytes) -> None:
        self.lines.put(line if line.endswith(b"\n") else line + b"\n")

    def end_input(self) -> None:
        self.lines.put(None)

    def _write(self) -> None:
        stdin = self.proc.stdin
        while (line := self.lines.get()) is not None:
            try:
                stdin.write(line)
                stdin.flush()
            except OSError:
                return  # the child has exited; its reader reports it
        try:
            stdin.close()
        except OSError:
            pass

    def kill_tree(self) -> None:
        """uv does not end the Python it started when it is killed: end the whole tree."""
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            self.proc.kill()


class Launcher:
    def __init__(self, data: dict[str, Any], command: list[str], out: BinaryIO, wait: float = WAIT) -> None:
        self.data, self.command, self.out, self.wait = data, command, out, wait
        self.lock = threading.Lock()  # the state below; never held while blocking on a pipe
        self.out_lock = threading.Lock()
        self.ready = False  # the current child has answered; never False again for it
        self.dead: int | None = None  # the exit code of a child that exited before it was ready
        self.sent = False  # anything sent to the current child yet
        self.answered: set[str] = set()  # ids answered here; the child's answers to them are dropped
        self.held: dict[str, tuple[bytes, threading.Timer]] = {}  # tool calls waiting, in arrival order
        self.modern: bool | None = None  # the era the client's first request chose (None: no request yet)
        self.child = self._start()

    def _start(self) -> Child:
        child = Child(self.command)
        self.sent = False
        threading.Thread(target=self._read_child, args=(child,), daemon=True).start()
        return child

    # client -> child
    def client_line(self, line: bytes) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            msg = None
        if not isinstance(msg, dict):
            msg = {}
        method, has_id = msg.get("method"), "id" in msg
        if self.ready:  # set only after the held calls were queued, so nothing overtakes them
            self.child.send(line)
            return
        with self.lock:
            if self.modern is None and has_id and isinstance(method, str):
                self.modern = method != "initialize" and self._has_envelope(msg)
            if self.ready:
                self.child.send(line)
            elif has_id and method in LOCAL and self._served_version(msg):
                self._answer(msg, line, result=self.data[LOCAL[method]])
            elif has_id and method == "initialize" and self.modern:
                self._answer(msg, line, error=self._refusal(msg))
            elif method == CANCELLED and self._drop_held(msg):
                pass
            elif self.dead is not None and not (has_id and method == "tools/call" and self.modern):
                if has_id and method:
                    self._refuse(msg)
            elif has_id and method == "tools/call":
                if self.dead is not None:  # the last start failed: try again for this call
                    self.dead, self.child = None, self._start()
                self._hold(msg, line)
            else:
                self._send(line)

    def _send(self, line: bytes) -> None:
        self.sent = True
        self.child.send(line)

    def _hold(self, msg: dict[str, Any], line: bytes) -> None:
        key = _key(msg["id"])
        timer = threading.Timer(self.wait, self._expire, [key, msg["id"]])
        timer.daemon = True
        self.held[key] = (line, timer)
        timer.start()
        if not self.sent and self._has_envelope(msg):
            # the child has nothing to answer yet, so it could never become ready: ask it something
            # harmless, in the era this call chose
            self.answered.add(_key(PROBE_ID))
            probe = {"jsonrpc": "2.0", "id": PROBE_ID, "method": "server/discover",
                     "params": {"_meta": msg["params"]["_meta"]}}
            self._send(json.dumps(probe).encode())

    def _answer(self, msg: dict[str, Any], line: bytes, **body: Any) -> None:
        """Answer here; the child gets the request too (its era, its markers), its answer is dropped."""
        self.answered.add(_key(msg["id"]))
        self._reply(msg["id"], **body)
        if self.dead is None:
            self._send(line)

    def _refusal(self, msg: dict[str, Any]) -> dict[str, Any]:
        error = json.loads(json.dumps(self.data["initialize_refused"]))
        params = msg.get("params")
        if isinstance(error.get("data"), dict) and isinstance(params, dict):
            error["data"]["requested"] = params.get("protocolVersion")
        return error

    def _drop_held(self, msg: dict[str, Any]) -> bool:
        params = msg.get("params")
        held = self.held.pop(_key(params.get("requestId")), None) if isinstance(params, dict) else None
        if held is not None:
            held[1].cancel()
        return held is not None

    @staticmethod
    def _has_envelope(msg: dict[str, Any]) -> bool:
        params = msg.get("params")
        meta = params.get("_meta") if isinstance(params, dict) else None
        return isinstance(meta, dict) and META_VERSION in meta

    def _served_version(self, msg: dict[str, Any]) -> bool:
        return self._has_envelope(msg) and msg["params"]["_meta"][META_VERSION] in self.data["versions"]

    def _expire(self, key: str, request_id: Any) -> None:
        with self.lock:
            if self.held.pop(key, None) is not None:
                self._tool_text(request_id, self.data["texts"]["preparing"])

    def _refuse(self, msg: dict[str, Any]) -> None:
        text = self.data["texts"]["not_started"].format(code=self.dead)
        if msg["method"] == "tools/call":
            self._tool_text(msg["id"], text)
        else:
            self._reply(msg["id"], error={"code": -32603, "message": text})

    # child -> client
    def _read_child(self, child: Child) -> None:
        for line in child.proc.stdout:
            if not self.ready:
                with self.lock:
                    if not self.ready:
                        for held, timer in self.held.values():
                            timer.cancel()
                            child.send(held)
                        self.held.clear()
                        self.ready = True
            if self.answered and self._drop(line):
                continue
            self._write(line)
        code = child.proc.wait()
        child.end_input()
        with self.lock:
            if not self.ready:
                self.dead = code
                for line, timer in self.held.values():
                    timer.cancel()
                    self._refuse(json.loads(line))
                self.held.clear()
                return
        self.out.flush()
        os._exit(_status(code))  # the real server ended: so does this one, as the server alone did

    def _drop(self, line: bytes) -> bool:
        try:
            msg = json.loads(line)
        except ValueError:
            return False
        if not isinstance(msg, dict) or "method" in msg or "id" not in msg:
            return False
        with self.lock:
            key = _key(msg["id"])
            if key in self.answered:
                self.answered.discard(key)
                return True
        return False

    def _reply(self, request_id: Any, **body: Any) -> None:
        self._write(json.dumps({"jsonrpc": "2.0", "id": request_id, **body}).encode() + b"\n")

    def _tool_text(self, request_id: Any, text: str) -> None:
        result = dict(self.data["call_result"], content=[{"type": "text", "text": text}], isError=True)
        self._reply(request_id, result=result)

    def _write(self, line: bytes) -> None:
        with self.out_lock:
            self.out.write(line)
            self.out.flush()

    def close(self) -> int:
        """The client has gone: a ready child finishes on its own; one still starting is ended."""
        with self.lock:
            child = self.child
            if not self.ready and child.proc.poll() is None:
                child.kill_tree()
        child.end_input()
        return _status(child.proc.wait())


def main(child: list[str] | None = None, wait: float = WAIT) -> None:
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    launcher = Launcher(data, child or child_command(), sys.stdout.buffer, wait)
    for line in sys.stdin.buffer:
        launcher.client_line(line)
    sys.exit(launcher.close())


if __name__ == "__main__":
    main()
