"""The origin lock against HTTP redirects, on a local server with two host names.

The server listens on 127.0.0.1; http://127.0.0.1:<port> and http://localhost:<port> are
two origins for the browser. Needs Chromium, not the internet.
"""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from certinia_i18n_explorer.server import Explorer


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _html(self, title: str, body: str = "") -> None:
        data = f"<!doctype html><html lang=en><title>{title}</title><body>{body}</body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        port = self.server.server_address[1]
        other = f"http://127.0.0.1:{port}/x"
        if self.path == "/start":
            self._redirect(f"http://localhost:{port}/home")
        elif self.path == "/off":
            self._redirect(other)
        elif self.path == "/home":
            self._html("Home", f'<a data-testid="direct" href="{other}">direct</a>'
                               '<a data-testid="redirect" href="/off">redirect</a>'
                               '<a data-testid="new-tab" href="/off" target="_blank">new tab</a>'
                               f'<a data-testid="direct-tab" href="{other}" target="_blank">direct tab</a>')
        elif self.path == "/x":
            self._html("Other")
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


@pytest.fixture
def port():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    return tmp_path


def text_of(result) -> str:
    return "\n".join(block.text for block in result.content if block.type == "text")


def test_the_lock_follows_the_start_redirect_and_refuses_redirects_off_the_site(port, project):
    typed, effective = f"http://127.0.0.1:{port}", f"http://localhost:{port}"
    home, other = f"{effective}/home", f"{typed}/x"

    async def scenario():
        explorer = Explorer()
        results = {"start": await explorer.call("start_run", {"arguments": f"{typed}/start --max-tool-calls 30"})}
        for name in ("direct", "redirect", "new-tab", "direct-tab"):
            results[name] = await explorer.call("click", {"target": {"testid": name}})
        results["navigate"] = await explorer.call("navigate", {"url": "/off"})
        results["info"] = await explorer.call("page_info", {})
        results["finish"] = await explorer.call("finish", {"summary": "redirect test"})
        await explorer.close()
        return results

    r = asyncio.run(scenario())
    assert not r["start"].is_error, text_of(r["start"])
    assert f"site {effective} ·" in text_of(r["start"])
    assert f"navigated: {home} · status 200" in text_of(r["start"])
    # a link straight to the other host: the route guard keeps the browser where it is
    for name in ("direct", "direct-tab"):
        assert text_of(r[name]).startswith(f"clicked · now {home} (same page) · dialog open: no\n\n[budget]"), name
    redirected = (f"refused: redirected off the site to {other}, which is not on {effective}. "
                  f"The browser is back on {home}.")
    for name in ("redirect", "new-tab", "navigate"):
        assert not r[name].is_error, text_of(r[name])
        assert redirected in text_of(r[name]), name
    assert f"URL: {home}" in text_of(r["info"])

    (run_dir,) = (project / "i18n-explorer-runs").iterdir()
    run = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))["run"]
    assert (run["base_url"], run["typed_origin"], run["effective_origin"]) == (f"{typed}/start", typed, effective)
    events = [json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()]
    blocked = {e["tool"] + ":" + e["args"].get("target", {}).get("testid", ""): e.get("blocked_navigations")
               for e in events if e["tool"] in ("click", "navigate")}
    assert blocked == {"click:direct": [other], "click:redirect": [other], "click:new-tab": [other],
                       "click:direct-tab": [other], "navigate:": [other]}
    assert all(e.get("url") == home for e in events if e["tool"] in ("click", "navigate", "page_info"))
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert f"| Site | <{effective}> (the base URL redirected there from <{typed}>) |" in report
