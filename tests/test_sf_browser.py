"""The browser in a Salesforce run: the org lock, Setup off limits, the frontdoor URL kept out
of every output, settle and toasts.

The last test runs a run on a local server that imitates the frontdoor redirect and a
Lightning page (a spinner, then content after a slow request; a toast). Needs Chromium,
not Salesforce and not the internet.
"""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import BrowserSession, Org, Refused, off_limits, redact
from certinia_i18n_explorer.options import HOME as HOME_PATH, OptionsError, parse
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.texts import load_texts

SANDBOX = "https://platotech--test.sandbox.my.salesforce.com"
ORG = Org.from_instance_url(SANDBOX)


def test_the_org_hosts_come_from_the_instance_url():
    assert ORG.name == "platotech--test"
    assert ORG.hosts == {"platotech--test.sandbox.my.salesforce.com", "platotech--test.sandbox.lightning.force.com",
                         "platotech--test.sandbox.file.force.com"}
    assert ORG.origin == "https://platotech--test.sandbox.lightning.force.com"
    prod = Org.from_instance_url("https://acme.my.salesforce.com/")
    assert prod.hosts == {"acme.my.salesforce.com", "acme.lightning.force.com", "acme.file.force.com"}


@pytest.mark.parametrize("url", ["https://login.salesforce.com", "https://my.salesforce.com",
                                 "https://a.b.my.salesforce.com", "https://acme.lightning.force.com"])
def test_an_instance_url_that_is_not_my_domain_is_rejected(url):
    with pytest.raises(ValueError, match="not a My Domain URL"):
        Org.from_instance_url(url)


@pytest.mark.parametrize("url, allowed", [
    ("https://platotech--test.sandbox.lightning.force.com/lightning/page/home", True),
    ("https://platotech--test.sandbox.my.salesforce.com/lightning/page/home", True),
    ("https://platotech--test.sandbox.file.force.com/secur/contentDoor", True),
    ("https://PLATOTECH--TEST.sandbox.lightning.force.com:443/lightning/n/x", True),
    ("http://platotech--test.sandbox.lightning.force.com/", False),  # other scheme
    ("https://platotech--test.sandbox.lightning.force.com:8443/", False),  # other port
    ("https://evil--test.sandbox.lightning.force.com/", False),  # another org
    ("https://platotech--test.sandbox.lightning.force.com.evil.example/", False),
    ("https://platotech--test.lightning.force.com/", False),  # production of the same name
    ("https://test.salesforce.com/", False),
    ("https://pqatesting.sharepoint.com/:v:/r/sites/PLATO/x", False),
    ("https://platotech--test.sandbox.lightning.force.com/lightning/setup/SetupOneHome/home", False),
    ("https://platotech--test.sandbox.my.salesforce-setup.com/lightning/setup/SetupOneHome/home", False),
])
def test_the_org_lock(url, allowed):
    assert ORG.allows(url) is allowed


@pytest.mark.parametrize("url, blocked", [
    ("https://x.sandbox.lightning.force.com/lightning/setup/SetupOneHome/home", True),
    ("https://x.sandbox.lightning.force.com/lightning/setup", True),
    ("https://x.sandbox.my.salesforce.com/setup/forcecomHomepage.apexp", True),
    ("https://x.sandbox.my.salesforce.com/ui/setup/Setup", True),
    ("https://x.sandbox.my.salesforce-setup.com/", True),
    ("https://x.sandbox.lightning.force.com/secur/logout.jsp", True),
    ("https://x.sandbox.lightning.force.com/lightning/page/home", False),
    ("https://x.sandbox.lightning.force.com/lightning/setupassistant", False),
    ("https://x.sandbox.lightning.force.com/lightning/n/pse__Timesheet_Entry", False),
    ("https://x.sandbox.lightning.force.com/lightning/n/pse__Time_Entry", True),
    ("https://x.sandbox.lightning.force.com/lightning/n/PSE__TIME_ENTRY?c__week=1", True),
    ("javascript:void(0);", False),
])
def test_setup_log_out_and_the_old_time_entry_page_are_off_limits(url, blocked):
    assert off_limits(url) is blocked


def test_a_setup_url_gets_its_own_refusal():
    browser = BrowserSession(base_url=SANDBOX + "/lightning/page/home", messages=load_texts(), org=ORG)
    assert browser.origin == ORG.origin
    with pytest.raises(Refused, match="is Setup or log out, which are off limits"):
        browser.check_navigation("/lightning/setup/SetupOneHome/home")
    with pytest.raises(Refused, match="is not in the Salesforce org"):
        browser.check_navigation("https://pqatesting.sharepoint.com/x")
    assert browser.check_navigation("/lightning/n/pse__Timesheet_Entry") == \
        SANDBOX + "/lightning/n/pse__Timesheet_Entry"
    with pytest.raises(Refused, match="is the old Time Entry page, which this org does not use .* the Time Entry "
                                      "tab on the home page"):
        browser.check_navigation("/lightning/n/pse__Time_Entry")


def test_redact_drops_login_urls_and_secrets():
    url = f"{SANDBOX}/secur/frontdoor.jsp?otp=abc123SECRET456&startURL=%2Flightning%2Fpage%2Fhome&cshc=x"
    text = redact(f'url "{url}" and {url}\nnext line', ("abc123SECRET456",))
    assert "SECRET" not in text and "startURL" not in text
    assert text == (f'url "{SANDBOX}/secur/frontdoor.jsp?[redacted]" and {SANDBOX}/secur/frontdoor.jsp?[redacted]'
                    "\nnext line")
    assert redact("https://h/secur/contentDoor?startURL=x&skipRedirect=1 rest") == \
        "https://h/secur/contentDoor?[redacted] rest"
    assert redact("https://h/lightning/page/home?a=1") == "https://h/lightning/page/home?a=1"


def test_the_role_option():
    opts = parse("--role staff --max-tool-calls 5")
    assert (opts.role, opts.base_url, opts.limits.max_tool_calls) == ("staff", "", 5)


@pytest.mark.parametrize("arguments, message", [
    ("--role staff https://site.example", "leave out the URL"),
    ("--role ''", "--role must not be empty"),
    ("--role staff --start /lightning/page/home", "unknown option --start"),  # a run always starts on home
    ("https://site.example --lang fr:fr_CA", "--lang needs --role"),
])
def test_invalid_role_options(arguments, message):
    with pytest.raises(OptionsError, match=message):
        parse(arguments)


# -- a run on a local imitation of Salesforce -----------------------------------
SECRET = "otpSECRET0123456789"

HOME = """<!doctype html><html lang=en><title>Home | Salesforce</title><body>
<main><h1>Timesheet Entry</h1>
<div id=spin class="slds-spinner_container"><div class="slds-spinner" role=status
  style="width:32px;height:32px">Loading...</div></div></main>
<script>
fetch('/aura?r=1').then(() => {
  document.getElementById('spin').remove();
  document.querySelector('main').insertAdjacentHTML('beforeend',
    '<p>Nothing to see here yet</p><button id=today>Today</button>' +
    '<label>Hours <input id=hours></label>' +
    '<a href="/lightning/setup/SetupOneHome/home">Setup</a>' +
    '<a href="/lightning/setup/SetupOneHome/home" target="_blank">Setup tab</a>' +
    '<a href="/lightning/n/pse__Time_Entry">Time Entry</a>' +
    '<button id=oldui>Time Entry menu</button>' +
    '<a href="https://elsewhere.example/x">Elsewhere</a>');
  // Lightning's navigation items route in the page (no request): like the app menu's Time Entry item
  document.getElementById('oldui').onclick = () => history.pushState({}, '', '/lightning/n/pse__Time_Entry');
  document.getElementById('today').onclick = () => {
    document.body.insertAdjacentHTML('beforeend',
      '<div id=toast class="forceToastMessage slds-notify--toast slds-theme--info">' +
      '<span class="slds-assistive-text">Info notification.</span><span class=toastTitle></span>' +
      '<span class=toastMessage>You are currently viewing the current week.</span>' +
      '<button>Close</button></div>');
    setTimeout(() => document.getElementById('toast').remove(), 300);
  };
});
</script></body></html>"""

EMPTY = "<!doctype html><html lang=en><title>Empty</title><body><main><h1>Only a heading</h1></main></body></html>"


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/secur/frontdoor.jsp":  # like Salesforce: 200, then a script redirect
            self._send("<!doctype html><script>setTimeout(() => location.replace('/lightning/page/home'), 100)"
                       "</script>")
        elif path == "/aura":
            time.sleep(1.2)  # Apex answers while the DOM sits still
            self._send("{}", "application/json")
        elif path == "/lightning/page/home":
            self._send(HOME)
        elif path == "/lightning/page/empty":
            self._send(EMPTY)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


@pytest.fixture
def port():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def text_of(result) -> str:
    return "\n".join(block.text for block in result.content if block.type == "text")


def test_a_salesforce_run_settles_collects_toasts_refuses_setup_and_hides_the_frontdoor_url(
        port, tmp_path, monkeypatch):
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    site = f"http://127.0.0.1:{port}"
    org = Org(name="local", hosts=frozenset({"127.0.0.1"}), origin=site, scheme="http", port=port)
    frontdoor = f"{site}/secur/frontdoor.jsp?otp={SECRET}&startURL=%2Flightning%2Fpage%2Fhome"
    monkeypatch.setattr(server_module, "salesforce",
                        lambda opts: (site + HOME_PATH, org, lambda: frontdoor))

    async def scenario():
        explorer = Explorer()
        r = {"start": await explorer.call("start_run", {"arguments": "--role staff --max-tool-calls 30"})}
        r["read"] = await explorer.call("read_page", {})
        r["today"] = await explorer.call("click", {"target": {"role": "button", "name": "Today"}})
        r["fill"] = await explorer.call("fill", {"target": {"role": "textbox", "name": "Hours"}, "value": "8"})
        r["setup_link"] = await explorer.call("click", {"target": {"role": "link", "name": "Setup"}})
        r["setup_tab"] = await explorer.call("click", {"target": {"role": "link", "name": "Setup tab"}})
        r["elsewhere"] = await explorer.call("click", {"target": {"role": "link", "name": "Elsewhere"}})
        r["nav_setup"] = await explorer.call("navigate", {"url": "/lightning/setup/SetupOneHome/home"})
        r["old_link"] = await explorer.call("click", {"target": {"role": "link", "name": "Time Entry"}})
        r["old_menu"] = await explorer.call("click", {"target": {"role": "button", "name": "Time Entry menu"}})
        r["nav_old"] = await explorer.call("navigate", {"url": "/lightning/n/pse__Time_Entry"})
        r["nav_off"] = await explorer.call("navigate", {"url": "https://elsewhere.example/x"})
        explorer.session.browser.settle_cap_s = 1.5
        r["empty"] = await explorer.call("navigate", {"url": "/lightning/page/empty"})
        r["finish"] = await explorer.call("finish", {"summary": "salesforce browser test"})
        await explorer.close()
        return r

    r = asyncio.run(scenario())
    home = f"{site}/lightning/page/home"
    assert not r["start"].is_error, text_of(r["start"])
    assert f'opened {home} as role staff · title "Home | Salesforce"' in text_of(r["start"])
    # settle waited for the slow request: the content is there at once
    assert "Nothing to see here yet" in text_of(r["read"])
    assert "Loading..." not in text_of(r["read"])
    assert 'toast (info): "You are currently viewing the current week."' in text_of(r["today"])
    assert "Info notification" not in text_of(r["today"])
    for name in ("setup_link", "setup_tab"):
        assert not r[name].is_error, text_of(r[name])
        assert (f"refused: the action led to {site}/lightning/setup/SetupOneHome/home, which is Setup or log out "
                f"and off limits in this run. The browser is back on {home}.") in text_of(r[name]), name
    assert ("refused: the action led out of the Salesforce org to https://elsewhere.example/x. "
            f"The browser is back on {home}.") in text_of(r["elsewhere"])
    assert "refused: /lightning/setup/SetupOneHome/home is Setup or log out" in text_of(r["nav_setup"])
    for name in ("old_link", "old_menu"):
        assert (f"refused: the action led to {site}/lightning/n/pse__Time_Entry, the old Time Entry page, which "
                f"this org does not use and this run does not test. The browser is back on {home}. The timesheet "
                "is the Time Entry tab on the home page.") in text_of(r[name]), (name, text_of(r[name]))
    assert ("refused: /lightning/n/pse__Time_Entry is the old Time Entry page, which this org does not use and "
            "this run does not test. The timesheet is the Time Entry tab on the home page (/lightning/page/home).") \
        in text_of(r["nav_old"])
    assert "refused: https://elsewhere.example/x is not in the Salesforce org (127.0.0.1)" in text_of(r["nav_off"])
    assert ("note: the page was still loading after 1.5 s (waiting for: content)."
            in text_of(r["empty"])), text_of(r["empty"])

    (run_dir,) = (tmp_path / "i18n-explorer-runs").iterdir()
    events = [json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()]
    start = events[0]
    assert start["settle"]["settled"] and start["settle"]["ms"] >= 1000, start["settle"]
    assert start["url"] == home
    today = next(e for e in events if e["tool"] == "click" and e["args"]["target"]["name"] == "Today")
    assert today["toasts"] == [{"kind": "info", "title": "",
                                "message": "You are currently viewing the current week."}]
    fill = next(e for e in events if e["tool"] == "fill")
    assert fill["settle"]["settled"], fill
    assert 'value now "8"' in text_of(r["fill"])
    run = json.loads((run_dir / "findings.json").read_text(encoding="utf-8"))["run"]
    assert (run["base_url"], run["effective_origin"]) == (home, site)
    for file in run_dir.rglob("*"):
        if file.is_file() and file.suffix != ".png":
            content = file.read_text(encoding="utf-8")
            assert SECRET not in content and "frontdoor.jsp?otp" not in content, file.name
