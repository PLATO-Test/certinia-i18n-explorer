"""The browser in a Salesforce run: the org lock, Setup off limits, the frontdoor URL kept out
of every output, settle and toasts.

The last test runs a run on a local server that imitates the frontdoor redirect and a
Lightning page (a spinner, then content after a slow request; a toast). Needs Chromium,
not Salesforce and not the internet.
"""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import BrowserSession, Org, Refused, off_limits, origin_of, redact
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.texts import load_texts
from helpers import Handler, isolated_environment, local_org, serve, text_of

SANDBOX = "https://example--test.sandbox.my.salesforce.com"
ORG = Org.from_instance_url(SANDBOX)


def test_the_org_hosts_come_from_the_instance_url():
    assert ORG.name == "example--test"
    assert ORG.hosts == {"example--test.sandbox.my.salesforce.com", "example--test.sandbox.lightning.force.com",
                         "example--test.sandbox.file.force.com"}
    assert ORG.origin == "https://example--test.sandbox.lightning.force.com"
    prod = Org.from_instance_url("https://acme.my.salesforce.com/")
    assert prod.hosts == {"acme.my.salesforce.com", "acme.lightning.force.com", "acme.file.force.com"}


@pytest.mark.parametrize("url", ["https://login.salesforce.com", "https://my.salesforce.com",
                                 "https://a.b.my.salesforce.com", "https://acme.lightning.force.com"])
def test_an_instance_url_that_is_not_my_domain_is_rejected(url):
    with pytest.raises(ValueError, match="not a My Domain URL"):
        Org.from_instance_url(url)


@pytest.mark.parametrize("url, allowed", [
    ("https://example--test.sandbox.lightning.force.com/lightning/page/home", True),
    ("https://example--test.sandbox.my.salesforce.com/lightning/page/home", True),
    ("https://example--test.sandbox.file.force.com/secur/contentDoor", True),
    ("https://EXAMPLE--TEST.sandbox.lightning.force.com:443/lightning/n/x", True),
    ("http://example--test.sandbox.lightning.force.com/", False),  # other scheme
    ("https://example--test.sandbox.lightning.force.com:8443/", False),  # other port
    ("https://evil--test.sandbox.lightning.force.com/", False),  # another org
    ("https://example--test.sandbox.lightning.force.com.evil.example/", False),
    ("https://example--test.lightning.force.com/", False),  # production of the same name
    ("https://test.salesforce.com/", False),
    ("https://example-tenant.sharepoint.com/:v:/r/sites/TEAM/x", False),
    ("https://example--test.sandbox.lightning.force.com/lightning/setup/SetupOneHome/home", False),
    ("https://example--test.sandbox.my.salesforce-setup.com/lightning/setup/SetupOneHome/home", False),
    ("https://someone@example--test.sandbox.lightning.force.com/", True),  # userinfo is not part of the host
    ("https://example--test.sandbox.lightning.force.com@evil.example/", False),
    ("https://example--test.sandbox.lightning.force.com:notaport/", False),
    ("https://www.example--test.sandbox.lightning.force.com/", False),  # no www twin, no other subdomain
    ("javascript:alert(1)", False),
    ("mailto:someone@example--test.sandbox.lightning.force.com", False),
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


def test_origin_of_normalises_scheme_host_and_port():
    assert origin_of("HTTPS://user:pw@X.Sandbox.My.Salesforce.com:443/x?y=1") == "https://x.sandbox.my.salesforce.com"
    assert origin_of("http://127.0.0.1:5001/") == "http://127.0.0.1:5001"
    assert origin_of("http://[::1]:5001/") == "http://[::1]:5001"


def test_relative_paths_resolve_against_the_current_page():
    browser = BrowserSession(base_url=SANDBOX + "/lightning/page/home", messages=load_texts(), org=ORG)
    assert browser.check_navigation("/lightning/o/Account/home") == SANDBOX + "/lightning/o/Account/home"
    assert browser.check_navigation("other") == SANDBOX + "/lightning/page/other"
    with pytest.raises(Refused, match="is not in the Salesforce org"):
        browser.check_navigation("//other.example/path")


def test_a_setup_url_gets_its_own_refusal():
    browser = BrowserSession(base_url=SANDBOX + "/lightning/page/home", messages=load_texts(), org=ORG)
    assert browser.origin == ORG.origin
    with pytest.raises(Refused, match="is Setup or log out, which are off limits"):
        browser.check_navigation("/lightning/setup/SetupOneHome/home")
    with pytest.raises(Refused, match="is not in the Salesforce org"):
        browser.check_navigation("https://example-tenant.sharepoint.com/x")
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


class Site(Handler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/secur/frontdoor.jsp":  # like Salesforce: 200, then a script redirect
            self.send_body("<!doctype html><script>setTimeout(() => location.replace('/lightning/page/home'), 100)"
                           "</script>")
        elif path == "/aura":
            time.sleep(1.2)  # Apex answers while the DOM sits still
            self.send_body("{}", "application/json")
        elif path == "/lightning/page/home":
            self.send_body(HOME)
        elif path == "/lightning/page/empty":
            self.send_body(EMPTY)
        else:
            self.not_found()


@pytest.fixture(scope="module")
def salesforce_run(tmp_path_factory):
    """One run on the imitation of Salesforce, shared by the tests below: read, a click that raises a toast, a
    fill, the ways out of the org and to Setup and the old Time Entry page, and a page that never settles."""
    project = tmp_path_factory.mktemp("salesforce-run")
    with isolated_environment(project), serve(Site) as site, pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(project))
        frontdoor = f"{site}/secur/frontdoor.jsp?otp={SECRET}&startURL=%2Flightning%2Fpage%2Fhome"
        monkeypatch.setattr(server_module, "salesforce",
                            lambda opts: server_module.SalesforceRun(site + "/lightning/page/home", local_org(site), lambda: frontdoor))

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

        results = asyncio.run(scenario())
    (run_dir,) = (project / "i18n-explorer-runs").iterdir()
    return SimpleNamespace(
        site=site, home=f"{site}/lightning/page/home", run_dir=run_dir,
        text={k: text_of(v) for k, v in results.items()}, errors={k for k, v in results.items() if v.is_error},
        events=[json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()])


@pytest.mark.browser
def test_salesforce_run_no_step_is_an_error(salesforce_run):
    assert salesforce_run.errors == set(), salesforce_run.text


@pytest.mark.browser
def test_salesforce_run_opens_the_org_as_the_role(salesforce_run):
    assert f'opened {salesforce_run.home} as role staff · title "Home | Salesforce"' in salesforce_run.text["start"]
    assert salesforce_run.events[0]["url"] == salesforce_run.home
    run = json.loads((salesforce_run.run_dir / "findings.json").read_text(encoding="utf-8"))["run"]
    assert (run["base_url"], run["effective_origin"]) == (salesforce_run.home, salesforce_run.site)


@pytest.mark.browser
def test_salesforce_run_settles_on_the_slow_request(salesforce_run):
    assert "Nothing to see here yet" in salesforce_run.text["read"] and "Loading..." not in salesforce_run.text["read"]
    start = salesforce_run.events[0]
    assert start["settle"]["settled"] and start["settle"]["ms"] >= 1000, start["settle"]
    fill = next(e for e in salesforce_run.events if e["tool"] == "fill")
    assert fill["settle"]["settled"], fill
    assert 'value now "8"' in salesforce_run.text["fill"]


@pytest.mark.browser
def test_salesforce_run_a_page_that_never_settles_says_so(salesforce_run):
    assert "note: the page was still loading after 1.5 s (waiting for: content)." in salesforce_run.text["empty"]


@pytest.mark.browser
def test_salesforce_run_collects_the_toast_of_an_action(salesforce_run):
    text = salesforce_run.text["today"]
    assert 'toast (info): "You are currently viewing the current week."' in text and "Info notification" not in text
    today = next(e for e in salesforce_run.events if e["tool"] == "click" and e["args"]["target"]["name"] == "Today")
    assert today["toasts"] == [{"kind": "info", "title": "", "message": "You are currently viewing the current week."}]


@pytest.mark.browser
def test_salesforce_run_refuses_setup_by_link_new_tab_and_navigate(salesforce_run):
    site, home, text = salesforce_run.site, salesforce_run.home, salesforce_run.text
    for name in ("setup_link", "setup_tab"):
        assert (f"refused: the action led to {site}/lightning/setup/SetupOneHome/home, which is Setup or log out "
                f"and off limits in this run. The browser is back on {home}.") in text[name], name
    assert "refused: /lightning/setup/SetupOneHome/home is Setup or log out" in text["nav_setup"]


@pytest.mark.browser
def test_salesforce_run_refuses_the_old_time_entry_page(salesforce_run):
    site, home, text = salesforce_run.site, salesforce_run.home, salesforce_run.text
    for name in ("old_link", "old_menu"):
        assert (f"refused: the action led to {site}/lightning/n/pse__Time_Entry, the old Time Entry page, which "
                f"this org does not use and this run does not test. The browser is back on {home}. The timesheet "
                "is the Time Entry tab on the home page.") in text[name], (name, text[name])
    assert ("refused: /lightning/n/pse__Time_Entry is the old Time Entry page, which this org does not use and "
            "this run does not test. The timesheet is the Time Entry tab on the home page (/lightning/page/home).") \
        in text["nav_old"]


@pytest.mark.browser
def test_salesforce_run_refuses_other_sites(salesforce_run):
    assert ("refused: the action led out of the Salesforce org to https://elsewhere.example/x. "
            f"The browser is back on {salesforce_run.home}.") in salesforce_run.text["elsewhere"]
    assert "refused: https://elsewhere.example/x is not in the Salesforce org (127.0.0.1)" in salesforce_run.text["nav_off"]
    blocked = [e.get("blocked_navigations") for e in salesforce_run.events if e["tool"] == "click"
               and e["args"]["target"]["name"] == "Elsewhere"]
    assert blocked == [["https://elsewhere.example/x"]]


@pytest.mark.browser
def test_salesforce_run_no_output_holds_the_frontdoor_url(salesforce_run):
    files = [f for f in salesforce_run.run_dir.rglob("*") if f.is_file() and f.suffix != ".png"]
    assert {f.name for f in files} >= {"findings.json", "report.md", "trajectory.jsonl"}
    for file in files:
        content = file.read_text(encoding="utf-8")
        assert SECRET not in content and "frontdoor.jsp?otp" not in content, file.name


@pytest.mark.browser
def test_the_browser_locale_follows_the_pass():
    """navigator.language and the Accept-Language header: en-US first, then the target; no fixed fr-CA."""
    seen: list[str] = []

    class Echo(Handler):
        def do_GET(self):
            seen.append(self.headers.get("Accept-Language", ""))
            self.send_body("<html><body>ok</body></html>")

    async def scenario(site) -> list[str]:
        session = BrowserSession(base_url=site + "/", messages=load_texts(), org=local_org(site))
        await session.start()
        try:
            out = []
            for locale in (None, "de-DE", "zh-CN"):
                if locale:
                    await session.set_locale(locale)
                await session.page.goto(site + "/")
                out.append(await session.page.evaluate("navigator.language"))
            return out
        finally:
            await session.close()

    with serve(Echo) as site:
        languages = asyncio.run(scenario(site))
    assert languages == ["en-US", "de-DE", "zh-CN"]
    assert seen == ["en-US", "de-DE", "zh-CN"]  # the whole header: what the report calls the browser locale


DIALOGS = """<!doctype html><html lang=en><title>Home | Salesforce</title><body><main><h1>Timesheet Entry</h1>
<button onclick="say(String(confirm('Supprimer cette feuille de temps ?')))">Delete</button>
<button onclick="alert('Saved.'); say('after alert')">Save</button>
<button onclick="say(prompt('Reason?', 'default reason'))">Reason</button>
<label>Hours <input id=hours oninput="window.onbeforeunload = (e) => { e.preventDefault(); e.returnValue = ''; }"></label>
<p id=answer>none</p></main>
<script>function say(text) { document.getElementById('answer').textContent = text; }</script></body></html>"""


class DialogSite(Handler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/secur/frontdoor.jsp":
            self.send_body("<!doctype html><script>location.replace('/lightning/page/home')</script>")
        elif path == "/lightning/page/home":
            self.send_body(DIALOGS)
        elif path == "/lightning/page/other":
            self.send_body("<!doctype html><html lang=en><title>Other</title><body><main><h1>Other</h1>"
                           "<button>Today</button></main></body></html>")
        else:
            self.not_found()


@pytest.mark.browser
def test_a_native_dialog_is_accepted_recorded_and_shown_to_the_agent(salesforce_site, tmp_path):
    """Decision (design §2): the agent's own action raised it, so a native dialog is accepted, as a person who
    meant the action would. Its type and text are recorded in the trajectory and shown in the action's result;
    a beforeunload ("leave this page?") is Chrome's own text, and the result says so."""
    salesforce_site(DialogSite)
    hours = {"target": {"role": "textbox", "name": "Hours"}, "value": "8"}

    async def scenario():
        explorer = Explorer()
        await explorer.call("start_run", {"arguments": "--role staff"})
        results = {}
        for name in ("Delete", "Save", "Reason"):
            results[name] = await explorer.call("click", {"target": {"role": "button", "name": name}})
            results[name + " read"] = await explorer.call("read_page", {})
        results["fill"] = await explorer.call("fill", hours)  # the page now asks before it is left
        results["leave"] = await explorer.call("navigate", {"url": "/lightning/page/other"})
        await explorer.close()
        return results

    r = asyncio.run(scenario())
    assert not any(result.is_error for result in r.values()), {k: text_of(v) for k, v in r.items()}
    assert 'native confirm: "Supprimer cette feuille de temps ?" (accepted)' in text_of(r["Delete"])
    assert 'text "true"' in text_of(r["Delete read"])  # confirm() returned true
    assert 'native alert: "Saved." (accepted)' in text_of(r["Save"])
    assert 'text "after alert"' in text_of(r["Save read"])
    assert 'native prompt: "Reason?" (accepted)' in text_of(r["Reason"])
    assert 'text "default reason"' in text_of(r["Reason read"])  # accepted with the page's own default
    assert "native" not in text_of(r["Delete read"]) + text_of(r["fill"])  # said once, by the action that raised it
    leave = text_of(r["leave"])
    assert ("native beforeunload: the browser's own \"leave this page?\" dialog (its text is Chrome's, not the "
            "application's: not a translation problem) (accepted: the page was left)") in leave, leave
    assert 'title "Other"' in leave

    (run_dir,) = (tmp_path / "i18n-explorer-runs").iterdir()
    events = [json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()]
    recorded = [(e["tool"], e.get("native_dialogs")) for e in events if e.get("native_dialogs")]
    assert recorded == [("click", [{"type": "confirm", "message": "Supprimer cette feuille de temps ?"}]),
                        ("click", [{"type": "alert", "message": "Saved."}]),
                        ("click", [{"type": "prompt", "message": "Reason?"}]),
                        ("navigate", [{"type": "beforeunload", "message": ""}])]


TALL = """<!doctype html><html lang=en><title>Home | Salesforce</title><body><main><h1>Timesheet Entry</h1>
<label>Status <select onchange="document.getElementById('picked').textContent = this.value">
<option value=open>Open</option><option value=closed>Closed</option></select></label>
<p id=picked>open</p><button>Today</button>
<div style="height:9000px">__ROWS__</div></main></body></html>""".replace(
    "__ROWS__", "".join(f"<p>Row {i} of a long timesheet with enough text to fill the page</p>" for i in range(400)))


class TallSite(Handler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/secur/frontdoor.jsp":
            self.send_body("<!doctype html><script>location.replace('/lightning/page/home')</script>")
        elif path == "/lightning/page/home":
            self.send_body(TALL)
        else:
            self.not_found()


@pytest.mark.browser
def test_select_page_info_a_truncated_read_and_a_clipped_full_page_screenshot(salesforce_site, tmp_path):
    salesforce_site(TallSite)

    async def scenario():
        explorer = Explorer()
        await explorer.call("start_run", {"arguments": "--role staff"})
        r = {"select": await explorer.call("select", {"target": {"role": "combobox", "name": "Status"}, "value": "Closed"}),
             "read": await explorer.call("read_page", {}),
             "info": await explorer.call("page_info", {}),
             "shot": await explorer.call("screenshot", {"full_page": True})}
        await explorer.close()
        return r

    r = asyncio.run(scenario())
    assert not any(result.is_error for result in r.values()), {k: text_of(v) for k, v in r.items()}
    assert 'selected "Closed"' in text_of(r["select"])
    read = text_of(r["read"])
    assert 'text "closed"' in read  # the page saw the change
    assert "[truncated at 16000 of " in read and "Row 399" not in read
    assert "html lang: en" in text_of(r["info"]) and "/lightning/page/home" in text_of(r["info"])
    assert "screenshot 1/20 saved" in text_of(r["shot"])
    (run_dir,) = (tmp_path / "i18n-explorer-runs").iterdir()
    shot = next(json.loads(line) for line in (run_dir / "trajectory.jsonl").read_text(encoding="utf-8").splitlines()
                if '"tool": "screenshot"' in line)
    assert (shot["full_page"], shot["clipped"]) == (True, True)
    png = (run_dir / shot["screenshot"]).read_bytes()
    assert int.from_bytes(png[20:24], "big") == 7900  # the PNG's height: the model's limit, not the page's
