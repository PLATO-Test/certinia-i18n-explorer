"""launcher.json: the real server's own answers, for launcher.py to give while the server starts.

`python -m certinia_i18n_explorer.launcher_data` starts the server, asks it as Claude Code does
(the stateless protocol: `server/discover`, `tools/list`, each with the `_meta` envelope) and
writes its results, the protocol versions it serves, the result of a `tools/call` (the
template of the launcher's own tool results) and the launcher's texts from texts/tools.yaml.
tests/test_launcher.py captures again and compares: regenerate after a change to the tools,
their texts, the version or the mcp package.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from mcp_types import LATEST_PROTOCOL_VERSION

from .launcher import DATA_FILE, META_VERSION
from .texts import load_texts

TIMEOUT_S = 60
META = {
    META_VERSION: LATEST_PROTOCOL_VERSION,
    "io.modelcontextprotocol/clientInfo": {"name": "certinia-i18n-explorer-launcher-data", "version": "0"},
    "io.modelcontextprotocol/clientCapabilities": {},
}
REQUESTS = {
    "discover": ("server/discover", {}),
    "tools_list": ("tools/list", {}),
    "call_result": ("tools/call", {"name": "launcher_data_probe", "arguments": {}}),
    # after a stateless request, as Claude Code's fallback when its discover probe timed out
    "initialize_refused": ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                          "clientInfo": {"name": "certinia-i18n-explorer-launcher-data", "version": "0"}}),
}


def capture() -> dict[str, Any]:
    """The server's results to REQUESTS (no CLAUDE_PLUGIN_DATA: it writes no startup markers)."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PLUGIN_DATA"}
    lines = [json.dumps({"jsonrpc": "2.0", "id": n, "method": method,
                         "params": params if method == "initialize" else {**params, "_meta": META}})
             for n, (method, params) in enumerate(REQUESTS.values())]
    # stdin stays open until every answer is in: at its end the server drops the requests in flight
    with subprocess.Popen([sys.executable, "-P", "-m", "certinia_i18n_explorer"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env) as server:
        server.stdin.write("\n".join(lines) + "\n")
        server.stdin.flush()
        results: dict[int, Any] = {}
        while len(results) < len(lines):
            line = server.stdout.readline()
            if not line:
                raise RuntimeError(f"the server ended after {len(results)} of {len(lines)} answers")
            msg = json.loads(line)
            if "id" in msg:
                results[msg["id"]] = msg["result"] if "result" in msg else msg["error"]
        server.stdin.close()
        server.wait(TIMEOUT_S)
    return {name: results[n] for n, name in enumerate(REQUESTS)}


def build() -> dict[str, Any]:
    data = capture()
    call = data["call_result"]
    if not call.get("isError"):
        raise RuntimeError(f"the probe call was expected to fail: {call}")
    messages = load_texts().messages
    if data["initialize_refused"].get("code") is None:
        raise RuntimeError(f"a late initialize was expected to be refused: {data['initialize_refused']}")
    return {
        "versions": data["discover"]["supportedVersions"],
        **data,
        "call_result": {k: v for k, v in call.items() if k not in ("content", "isError")},
        "texts": {"preparing": messages["launcher_preparing"], "not_started": messages["launcher_not_started"]},
    }


def text(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    Path(DATA_FILE).write_text(text(build()), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
