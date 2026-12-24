"""Helpers shared by the tests: a local HTTP server for the imitation pages, result texts, the hook script."""

import importlib.util
import json
import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from certinia_i18n_explorer import server as server_module, sf_cli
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


class LightningSite(Handler):
    """An imitation Salesforce site for a browser run: the frontdoor URL answers 200 with a script redirect to
    /lightning/page/home (as Salesforce does), and `pages` maps a path to its HTML. A subclass overrides `page`
    for a page that changes, or do_GET/do_POST for other answers."""
    pages: dict[str, str] = {}
    redirect_delay_ms = 0  # how long the frontdoor page waits before its redirect

    def page(self, path: str) -> str | None:
        return self.pages.get(path)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/secur/frontdoor.jsp":
            redirect = "location.replace('/lightning/page/home')"
            if self.redirect_delay_ms:
                redirect = f"setTimeout(() => {redirect}, {self.redirect_delay_ms})"
            self.send_body(f"<!doctype html><script>{redirect}</script>")
        elif (body := self.page(path)) is not None:
            self.send_body(body)
        else:
            self.not_found()


ENVIRONMENT = ("CLAUDE_PLUGIN_DATA", "CLAUDE_CONFIG_DIR", "I18N_EXPLORER_PROJECT_DIR", "PLAYWRIGHT_BROWSERS_PATH")


def write_usecase(project: Path, role: str = "staff", name: str = "UC-01") -> None:
    """usecases/<name>.md of a working folder, for a test whose run parses `--usecase UC-01`."""
    folder = project / "usecases"
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.md").write_text(f"---\nrole: {role}\n---\n# {name} Title\n\nDo it.\n", encoding="utf-8")


@contextmanager
def isolated_environment(folder: Path) -> Iterator[None]:
    """No plugin data folder and no working folder, and a Claude config folder of its own under `folder`, as
    long as the block runs; then the variables as they were. Restored by hand, not by monkeypatch: setup.main and
    sf_cli.main set CLAUDE_PLUGIN_DATA (setup.main also PLAYWRIGHT_BROWSERS_PATH) in os.environ themselves, and
    monkeypatch undoes only its own changes."""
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
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()  # a quick shutdown
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def local_org(site: str) -> Org:
    """An org whose only host is the local server: the org lock of a run on an imitation page."""
    port = int(site.rsplit(":", 1)[1])
    return Org(name="local", hosts=frozenset({"127.0.0.1"}), origin=site, scheme="http", port=port)


def run_on_site(monkeypatch, project: Path, site: str, otp: str = "x") -> None:
    """Make `start_run` open the imitation site instead of a sandbox (frontdoor URL `/secur/frontdoor.jsp?otp=<otp>`,
    then the home page), with `project` as the working folder: UC-01 is in it and the runs go there."""
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(project))
    write_usecase(project)
    frontdoor = f"{site}/secur/frontdoor.jsp?otp={otp}&startURL=%2Flightning%2Fpage%2Fhome"
    run_config = server_module.SalesforceRun(f"{site}/lightning/page/home", local_org(site), lambda: frontdoor)
    monkeypatch.setattr(server_module, "salesforce", lambda opts: run_config)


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


def unpacked_cli(root: Path, complete: bool = True) -> Path:
    """The files sf_cli looks for in an unpacked CLI (bin/node.exe, bin/run.js; without run.js when not complete)."""
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "node.exe").write_text("")
    if complete:
        (root / "bin" / "run.js").write_text("")
    return root


def fake_cli(data: Path, version: str = sf_cli.VERSION, complete: bool = True) -> Path:
    """An installed sf CLI of `version` in the data folder <data>/sf/<version>; returns that folder."""
    return unpacked_cli(data / "sf" / version, complete)


class Clock:
    """A clock the test moves by hand: `clock.now = 61.0`."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def only_run(folder: Path) -> Path:
    """The one run folder under <folder>/i18n-explorer-runs."""
    (run_dir,) = (folder / "i18n-explorer-runs").iterdir()
    return run_dir


def run_outputs(run_dir: Path) -> SimpleNamespace:
    """A run's outputs, read: `events` (trajectory.jsonl), `document` (findings.json) and `report` (report.md).
    One a run has not written is None (no trajectory: a start that failed; no report: a run still open)."""
    def read(name):
        path = run_dir / name
        return path.read_text(encoding="utf-8") if path.is_file() else None

    trajectory, document = read("trajectory.jsonl"), read("findings.json")
    return SimpleNamespace(
        events=None if trajectory is None else [json.loads(line) for line in trajectory.splitlines()],
        document=None if document is None else json.loads(document), report=read("report.md"))


def assert_no_secrets(run_dir: Path, secrets, written=("findings.json", "report.md", "trajectory.jsonl")) -> None:
    """None of `secrets` in any text output of a run (screenshots cannot be redacted), and the files `written` are
    there: an empty folder would pass the sweep."""
    files = [f for f in run_dir.rglob("*") if f.is_file() and f.suffix != ".png"]
    assert {f.name for f in files} >= set(written), sorted(f.name for f in files)
    for file in files:
        content = file.read_text(encoding="utf-8")
        for secret in secrets:
            assert secret not in content, (file.name, secret)
