"""adjust_approved on a local imitation of the Time Entry tab: the row menu, the dialog, a fake Aura POST.

The page has Approved rows (each record twice, like Bryntum: the left row holds the Status cell, the right
twin the `View Additional Actions` button), a menu with `Adjust Timecard`, a dialog with `Adjustment Reason`,
`Cancel` and `Adjust`, and posts the action to /aura as a form (`message` holds the JSON). The server marks a
timecard adjusted and shows no row for it after a reload, as the live page did. A timecard that is not in
the scan is never posted: the route guard aborts it. Needs Chromium.
"""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from certinia_i18n_explorer import browser
from certinia_i18n_explorer.browser import (BrowserSession, Org, ToolError, adjust_request_ids, aura_succeeded,
                                              redact_aura_post)
from certinia_i18n_explorer.texts import load_texts

pytest.importorskip("playwright.async_api")

T1, T2, T3 = "aHW000000000101", "aHW000000000102", "aHW000000000103"

PAGE = r"""<!doctype html><html lang=en><title>Home | Salesforce</title>
<body><main><c-time-entry></c-time-entry><h1>Home</h1><button>Today</button></main>
<script>
const APPROVED = __APPROVED__;
class TimeEntry extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({mode: "open"});
    const left = APPROVED.map((id, i) => `<div role=row data-id="r${i}" aria-rowindex=${i + 2}>` +
      `<div role=gridcell>Assignment ${i}</div><div role=gridcell>Approved</div></div>`).join("");
    const right = APPROVED.map((id, i) => `<div role=row data-id="r${i}" aria-rowindex=${i + 2}>` +
      `<div role=gridcell><button data-tc="${id}">View Additional Actions</button></div></div>`).join("");
    root.innerHTML = `<div role=treegrid><div role=rowgroup>${left}</div><div role=rowgroup>${right}</div></div>` +
      `<div id=menu role=menu hidden><div role=menuitem>Adjust Timecard</div><div role=menuitem>Copy</div></div>` +
      `<div id=dlg role=dialog aria-label="Adjust Timecard" hidden><p>You are about to adjust a timecard.</p>` +
      `<label>Adjustment Reason<textarea maxlength=255></textarea></label>` +
      `<button id=cancel>Cancel</button><button id=go>Adjust</button></div>`;
    let current = null;
    for (const b of root.querySelectorAll("button[data-tc]")) b.addEventListener("click", () => {
      current = b; root.getElementById("menu").hidden = false; });
    root.querySelector("[role=menuitem]").addEventListener("click", () => {
      root.getElementById("menu").hidden = true; root.getElementById("dlg").hidden = false; });
    root.getElementById("cancel").addEventListener("click", () => { root.getElementById("dlg").hidden = true; });
    root.getElementById("go").addEventListener("click", async () => {
      const reason = root.querySelector("textarea").value;
      if (!reason) return;
      const message = {actions: [{id: "1;a", descriptor: "aura://ApexActionController/ACTION$execute",
        params: {namespace: "pse", classname: "TMTE_AdjustmentsController", method: "adjustTimecard",
                 params: {timecardId: current.dataset.tc, adjustmentReason: reason}}}]};
      const body = new URLSearchParams({message: JSON.stringify(message), "aura.token": "SECRET-TOKEN"});
      try {
        // the live page also sent a POST that only names the method (no timecard Id in it)
        fetch("/aura?r=2", {method: "POST", body: new URLSearchParams({"aura.token": "SECRET-TOKEN",
          message: JSON.stringify({actions: [{descriptor: "aura://x", params: {method: "adjustTimecard"}}]})})});
        const r = await fetch("/aura?r=1&aura.ApexAction.execute=1", {method: "POST", body});
        if ((await r.text()).includes("SUCCESS")) {
          for (const row of root.querySelectorAll(`[data-id="r${APPROVED.indexOf(current.dataset.tc)}"]`)) {
            const cells = row.querySelectorAll("[role=gridcell]");
            if (cells[1]) cells[1].textContent = "Unsaved";
          }
        }
      } catch (e) { /* aborted by the guard */ }
      root.getElementById("dlg").hidden = true;
    });
  }
}
customElements.define("c-time-entry", TimeEntry);
</script></body></html>"""


SUCCESS = 'while(1);\n{"actions":[{"id":"1;a","state":"SUCCESS","returnValue":null}]}'


class State:
    """What the imitation server holds; the fixture resets every field before each test."""
    approved: list[str] = []
    posts: list[str] = []
    answer = SUCCESS
    leave_unsaved = False


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body, kind="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/secur/frontdoor.jsp":
            self._send("<!doctype html><script>location.replace('/lightning/page/home')</script>")
        elif path == "/lightning/page/home":
            page = PAGE.replace("__APPROVED__", json.dumps(State.approved))
            if State.leave_unsaved and State.posts:  # the page still shows the Unsaved copy after the reload
                page = page.replace("<h1>Home</h1>", "<h1>Home</h1><div role=row><span>Unsaved</span></div>")
            self._send(page)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_POST(self):
        post = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        message = json.loads(parse_qs(post)["message"][0])
        params = message["actions"][0]["params"].get("params")
        if not params:  # the extra POST that only names the method
            self._send("{}", "application/json")
            return
        State.posts.append(post)
        done = params["timecardId"]
        if not State.leave_unsaved:
            State.approved = [t for t in State.approved if t != done]
        self._send(State.answer, "application/json")


@pytest.fixture
def browser_session():
    State.approved, State.posts, State.answer, State.leave_unsaved = [T1, T2], [], SUCCESS, False
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}"
    org = Org(name="local", hosts=frozenset({"127.0.0.1"}), origin=url, scheme="http", port=port)
    session = BrowserSession(base_url=url + "/lightning/page/home", messages=load_texts(), org=org,
                             opener=lambda: url + "/secur/frontdoor.jsp?otp=x")
    yield session
    httpd.shutdown()
    httpd.server_close()


def drive(session, ids):
    async def scenario():
        await session.start()
        try:
            await session.open_org()
            try:
                return await session.adjust_approved(ids), None
            except ToolError as exc:
                return None, str(exc)
        finally:
            await session.close()
    return asyncio.run(scenario())


def test_each_approved_row_is_adjusted_through_its_menu_and_the_page_is_reloaded(browser_session):
    adjusted, error = drive(browser_session, [T1, T2])
    assert error is None and adjusted == [T1, T2]
    assert browser_session.last_settle["settled"], browser_session.last_settle  # the reload settled, not at the cap
    assert [json.loads(parse_qs(p)["message"][0])["actions"][0]["params"]["params"]["timecardId"]
            for p in State.posts] == [T1, T2]
    reasons = [json.loads(parse_qs(p)["message"][0])["actions"][0]["params"]["params"]["adjustmentReason"]
               for p in State.posts]
    assert reasons == ["i18n explorer cleanup"] * 2  # the reason was typed


def test_a_foreign_timecard_is_aborted_by_the_guard_and_never_reaches_the_server(browser_session, monkeypatch):
    """The page also holds T2, which the scan did not find. The guard aborts its POST, so the click's wait for
    the response runs to NAV_TIMEOUT_MS (shortened here); every POST that named the method is kept, redacted."""
    monkeypatch.setattr(browser, "NAV_TIMEOUT_MS", 3000)
    adjusted, error = drive(browser_session, [T1, T3])
    assert adjusted is None and "guard" in error and T2 in error and "SECRET-TOKEN" not in error
    assert [json.loads(parse_qs(p)["message"][0])["actions"][0]["params"]["params"]["timecardId"]
            for p in State.posts] == [T1]
    assert "POSTs that named adjustTimecard" in error and "chars left out" in error
    kept = browser_session.adjust_requests
    assert any(k["timecard_ids"] == [] for k in kept)  # the extra POST without an Id was let through
    assert all("SECRET-TOKEN" not in json.dumps(k) for k in kept)


def test_the_number_of_approved_rows_must_equal_the_scan(browser_session):
    adjusted, error = drive(browser_session, [T1])
    assert adjusted is None and "2 Approved rows" in error and State.posts == []


def test_a_response_that_is_not_success_stops(browser_session):
    State.answer = '{"actions":[{"id":"1;a","state":"ERROR","error":[{"message":"boom"}]}]}'
    adjusted, error = drive(browser_session, [T1, T2])
    assert adjusted is None and "not SUCCESS" in error


def test_an_unsaved_row_left_after_the_reload_is_an_error(browser_session):
    State.leave_unsaved = True
    State.approved = [T1]
    adjusted, error = drive(browser_session, [T1])
    assert adjusted is None and "Unsaved row is still on the page" in error


def message(*actions):
    from urllib.parse import urlencode
    return urlencode({"message": json.dumps({"actions": list(actions)}), "aura.token": "t"})


def adjust_action(params):
    return {"id": "1;a", "descriptor": "aura://ApexActionController/ACTION$execute",
            "params": {"namespace": "pse", "classname": "TMTE_AdjustmentsController", "method": "adjustTimecard",
                       "params": params}}


def test_adjust_request_ids_finds_every_timecard_id_whatever_the_layout():
    assert adjust_request_ids(message(adjust_action({"timecardId": T1}), adjust_action({"timecardId": T2}))) == [T1, T2]
    assert adjust_request_ids(message({"id": "2", "params": {"method": "other", "params": {"id": T1}}})) is None
    # another layout (the Id nested elsewhere, a second POST that only names the method)
    assert adjust_request_ids(message({"id": "1", "params": {"method": "adjustTimecard", "params": {"x": {"y": T3}}}})) == [T3]
    assert adjust_request_ids("x=adjustTimecard") == []  # names the method, holds no Id: adjusts nothing


def test_aura_response_parsing():
    assert aura_succeeded('while(1);\n{"actions":[{"state":"SUCCESS"}]}')
    assert not aura_succeeded('{"actions":[{"state":"SUCCESS"},{"state":"ERROR"}]}')
    assert not aura_succeeded("") and not aura_succeeded('{"actions":[]}') and not aura_succeeded("<html>")


def test_redact_aura_post_leaves_out_the_token_and_the_context():
    text = redact_aura_post("message=%7B%22a%22%3A1%7D&aura.context=%7Bbig%7D&aura.token=SECRET&sid=SECRET2")
    assert text == "message={\"a\":1}&aura.context=<5 chars left out>&aura.token=<6 chars left out>&sid=<7 chars left out>"
    assert redact_aura_post("") == "<0 chars, not a form>"


def test_the_real_bodies_of_a_live_adjust():
    """The two POSTs of run 20261208-152143 that name adjustTimecard (token and context left out): a telemetry
    call whose interactionKey names it (no timecard Id; the first guard refused it, runs 2 and 3), then the
    action itself."""
    from pathlib import Path
    telemetry, action = json.loads((Path(__file__).parent / "fixtures" / "adjust_requests.json").read_text("utf-8"))
    assert adjust_request_ids(telemetry["body"]) == []
    assert adjust_request_ids(action["body"]) == ["aHWAq0000001pmrOAA"]
    assert adjust_request_ids(action["body"].replace("pmrOAA", "pmrOAB")) == ["aHWAq0000001pmrOAB"]  # a foreign Id is seen
    assert redact_aura_post(action["body"]).count("aura.token") == 1
