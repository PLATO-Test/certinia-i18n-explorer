"""Helpers shared by the tests: a local HTTP server for the imitation pages, result texts, the hook script."""

import importlib.util
import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from certinia_i18n_explorer.browser import Org

ROOT = Path(__file__).resolve().parents[1]


class Handler(BaseHTTPRequestHandler):
    """A quiet request handler with the two answers the imitation pages need."""

    def log_message(self, *args):
        pass

    def send_body(self, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def not_found(self) -> None:
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()


ENVIRONMENT = ("CLAUDE_PLUGIN_DATA", "CLAUDE_CONFIG_DIR", "I18N_EXPLORER_PROJECT_DIR")


@contextmanager
def isolated_environment(folder: Path) -> Iterator[None]:
    """No plugin data folder and no working folder, and a Claude config folder of its own under `folder`, as
    long as the block runs; then the variables as they were. Restored by hand, not by monkeypatch: setup.main and
    sf_cli.main set CLAUDE_PLUGIN_DATA in os.environ themselves, and monkeypatch undoes only its own changes."""
    saved = {name: os.environ.get(name) for name in ENVIRONMENT}
    os.environ.pop("CLAUDE_PLUGIN_DATA", None)
    os.environ.pop("I18N_EXPLORER_PROJECT_DIR", None)
    os.environ["CLAUDE_CONFIG_DIR"] = str(folder / "claude")
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@contextmanager
def serve(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    """Serve `handler` on an ephemeral port of 127.0.0.1; yields the site's URL (http://127.0.0.1:<port>)."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def local_org(site: str) -> Org:
    """An org whose only host is the local server: the org lock of a run on an imitation page."""
    port = int(site.rsplit(":", 1)[1])
    return Org(name="local", hosts=frozenset({"127.0.0.1"}), origin=site, scheme="http", port=port)


def text_of(result) -> str:
    """The text of an Explorer.call result (a CallToolResult)."""
    return "\n".join(block.text for block in result.content if block.type == "text")


def load_sync_venv(monkeypatch):
    """hooks/sync_venv.py as a module (it is a script, not part of the package)."""
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # hooks/ ships with the plugin
    spec = importlib.util.spec_from_file_location("sync_venv", ROOT / "hooks" / "sync_venv.py")
    sync_venv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync_venv)
    return sync_venv
