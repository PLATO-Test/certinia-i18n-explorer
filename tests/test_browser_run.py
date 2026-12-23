"""The browser in a Salesforce run, on a local server that imitates the frontdoor redirect and a Lightning page
(a spinner, then content after a slow request; a toast; native dialogs; a tall page): the lock, settle, toasts,
requests whose page or frame is gone, the browser locale per pass, and the frontdoor URL kept out of every
output. Needs Chromium, not Salesforce and not the internet."""

import asyncio
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest

from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import BrowserSession, Target
from certinia_i18n_explorer.server import Explorer
from certinia_i18n_explorer.texts import load_texts
from helpers import (Handler, LightningSite, assert_no_secrets, isolated_environment, local_org, only_run, run_outputs,
                     serve, text_of, write_usecase)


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
    '<a href="https://elsewhere.example/x">Elsewhere</a>' +
    '<button aria-label="Long text">' + 'x'.repeat(295) + '__SECRET__</button>');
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
</script></body></html>""".replace("__SECRET__", SECRET)

EMPTY = "<!doctype html><html lang=en><title>Empty</title><body><main><h1>Only a heading</h1></main></body></html>"


class Site(LightningSite):
    pages = {"/lightning/page/home": HOME, "/lightning/page/empty": EMPTY}
    redirect_delay_ms = 100

    def do_GET(self):
        if self.path.split("?")[0] == "/aura":
            time.sleep(1.2)  # Apex answers while the DOM sits still
            self.send_body("{}", "application/json")
        else:
            super().do_GET()


@pytest.fixture(scope="module")
def salesforce_run(tmp_path_factory):
    """One run on the imitation of Salesforce, shared by the tests below: read, a click that raises a toast, a
    fill, the ways out of the org and to Setup and the old Time Entry page, and a page that never settles."""
    project = tmp_path_factory.mktemp("salesforce-run")
    with isolated_environment(project), serve(Site) as site, pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(project))
        write_usecase(project)
        frontdoor = f"{site}/secur/frontdoor.jsp?otp={SECRET}&startURL=%2Flightning%2Fpage%2Fhome"
        monkeypatch.setattr(server_module, "salesforce",
                            lambda opts: server_module.SalesforceRun(site + "/lightning/page/home", local_org(site), lambda: frontdoor))

        async def scenario():
            explorer = Explorer()
            r = {"start": await explorer.call("start_run", {"arguments": "--usecase UC-01 --max-tool-calls 30"})}
            r["read"] = await explorer.call("read_page", {})
            r["inspect"] = await explorer.call("inspect", {"target": {"role": "button", "name": "Long text"}})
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
            r["finish"] = await explorer.call("finish", {"summary": "salesforce browser test", "skipped_steps": [], "deleted_rows": []})
            await explorer.close()
            return r

        results = asyncio.run(scenario())
    run_dir = only_run(project)
    return SimpleNamespace(
        site=site, home=f"{site}/lightning/page/home", run_dir=run_dir,
        text={k: text_of(v) for k, v in results.items()}, errors={k for k, v in results.items() if v.is_error},
        events=run_outputs(run_dir).events)


@pytest.mark.browser
def test_salesforce_run_no_step_is_an_error(salesforce_run):
    assert salesforce_run.errors == set(), salesforce_run.text


@pytest.mark.browser
def test_salesforce_run_opens_the_org_as_the_role(salesforce_run):
    assert f'opened {salesforce_run.home} as role staff · title "Home | Salesforce"' in salesforce_run.text["start"]
    assert salesforce_run.events[0]["url"] == salesforce_run.home
    run = run_outputs(salesforce_run.run_dir).document["run"]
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
def test_salesforce_run_inspect_redacts_the_text_before_it_cuts_it(salesforce_run):
    assert f'text "{"x" * 295}[reda"' in salesforce_run.text["inspect"], salesforce_run.text["inspect"]


@pytest.mark.browser
def test_salesforce_run_no_output_holds_the_frontdoor_url(salesforce_run):
    assert_no_secrets(salesforce_run.run_dir, (SECRET, "frontdoor.jsp?otp"))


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


class DialogSite(LightningSite):
    pages = {"/lightning/page/home": DIALOGS,
             "/lightning/page/other": "<!doctype html><html lang=en><title>Other</title><body><main><h1>Other</h1>"
                                      "<button>Today</button></main></body></html>"}


@pytest.mark.browser
def test_a_native_dialog_is_accepted_recorded_and_shown_to_the_agent(salesforce_site, tmp_path):
    """Decision (design §2): the agent's own action raised it, so a native dialog is accepted, as a person who
    meant the action would. Its type and text are recorded in the trajectory and shown in the action's result;
    a beforeunload ("leave this page?") is Chrome's own text, and the result says so."""
    salesforce_site(DialogSite)
    hours = {"target": {"role": "textbox", "name": "Hours"}, "value": "8"}

    async def scenario():
        explorer = Explorer()
        await explorer.call("start_run", {"arguments": "--usecase UC-01"})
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

    run_dir = only_run(tmp_path)
    events = run_outputs(run_dir).events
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


class TallSite(LightningSite):
    pages = {"/lightning/page/home": TALL}


@pytest.mark.browser
def test_select_page_info_a_truncated_read_and_a_clipped_full_page_screenshot(salesforce_site, tmp_path):
    salesforce_site(TallSite)

    async def scenario():
        explorer = Explorer()
        await explorer.call("start_run", {"arguments": "--usecase UC-01"})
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
    assert "screenshot 1/35 saved" in text_of(r["shot"])
    run_dir = only_run(tmp_path)
    shot = next(e for e in run_outputs(run_dir).events if e["tool"] == "screenshot")
    assert (shot["full_page"], shot["clipped"]) == (True, True)
    png = (run_dir / shot["screenshot"]).read_bytes()
    assert int.from_bytes(png[20:24], "big") == 7900  # the PNG's height: the model's limit, not the page's


# -- a request whose page or frame is gone -----------------------------------
# Chromium often reports no end for such a request, so settle must not wait for it. The site answers /hold only when
# the test releases it. 127.0.0.1 and localhost are two sites for Chromium, both of the org here.
CAP_S = 4.0
HOLD_PAGE = """<!doctype html><html lang=en><title>Hold</title><body><main><h1>Timesheet Entry</h1>
<p id=state>Nothing saved yet</p><button>Go</button>
<button onclick="save('/hold?save')">Save</button>
<button onclick="save('/hold?push'); history.pushState({}, '', '/lightning/page/pushed')">Push</button>
<button onclick="window.open('/lightning/page/tab', 'tab')">Tab</button>
<button onclick="document.querySelector('iframe').remove()">Remove</button></main>
<script>function save(url) {
  fetch(url, {method: 'POST'}).then(() => { document.getElementById('state').textContent = 'Saved'; });
}</script>__SCRIPT__</body></html>"""
KEEP_SENDING = "setInterval(() => fetch('/hold?again'), 50)"


class HoldSite(LightningSite):
    arrived: threading.Event  # a /hold request has reached the server
    release: threading.Event  # answer them
    pages = {f"/lightning/page/{name}": HOLD_PAGE.replace("__SCRIPT__", f"<script>{script}</script>") for name, script in {
        "home": "",
        "tab": f"if (window.name === 'tab') {KEEP_SENDING}",  # not when the main page opens the tab's URL
        "framed": "const f = document.createElement('iframe'); document.body.append(f);"
                  "f.src = `http://localhost:${location.port}/lightning/page/frame`",
        "frame": "fetch('/hold?frame')"}.items()}

    def do_GET(self):
        if self.path.startswith("/hold"):
            self.arrived.set()
            self.release.wait(60)
            try:
                self.send_body("{}", "application/json")
            except OSError:  # its page is gone
                pass
        else:
            super().do_GET()

    do_POST = do_GET


@asynccontextmanager
async def hold_session(path="home"):
    """A browser on a HoldSite of its own, with the page loaded but not settled."""
    held = type("Held", (HoldSite,), {"arrived": threading.Event(), "release": threading.Event()})
    with serve(held) as site:
        org = replace(local_org(site), hosts=frozenset({"127.0.0.1", "localhost"}))
        session = BrowserSession(base_url=f"{site}/lightning/page/home", messages=load_texts(), org=org, settle_cap_s=CAP_S)
        await session.start()
        try:
            await session.page.goto(f"{site}/lightning/page/{path}")
            yield session, held
        finally:
            held.release.set()
            await session.close()


async def arrived(held) -> None:
    assert await asyncio.to_thread(held.arrived.wait, 20), "no /hold request reached the server"


async def click(session, name: str):
    return await session.click(Target(role="button", name=name))


async def settle_of(session, action) -> dict:
    await action
    return session.last_settle


async def waits_until_released(session, held, action) -> dict:
    """The settle of an action that must wait for the held request: it is still waiting long after the page went
    quiet (0.5 s), and ends once the request is answered."""
    task = asyncio.ensure_future(settle_of(session, action))
    await arrived(held)
    done, _ = await asyncio.wait({task}, timeout=1.5)
    held.release.set()
    settle = await task
    assert not done, f"the settle did not wait for the request: {settle}"
    return settle


def run_cases(*cases) -> None:
    """Run the cases at the same time; report every one that failed."""
    async def scenario():
        return await asyncio.gather(*(case() for case in cases), return_exceptions=True)

    failed = [f"{case.__name__}: {error!r}" for case, error in zip(cases, asyncio.run(scenario())) if error]
    assert not failed, "\n".join(failed)


@pytest.mark.browser
def test_settle_does_not_wait_for_the_requests_of_a_closed_tab():
    async def closed_tab():
        async with hold_session() as (session, _):
            began = time.monotonic()
            result = await click(session, "Tab")  # settles on the open tab's requests, then closes it and opens its URL
            assert time.monotonic() - began >= CAP_S  # the open tab's requests count
            assert result.popup and result.popup.endswith("/lightning/page/tab"), result
            assert session.page.url == result.popup and session.page.context.pages == [session.page]
            settles = [session.last_settle, await settle_of(session, click(session, "Go"))]
            assert all(s["settled"] for s in settles), settles

    run_cases(closed_tab)


@pytest.mark.browser
def test_settle_does_not_wait_for_the_requests_of_the_old_context():
    async def new_locale():
        async with hold_session() as (session, held):
            old = session.page
            await old.evaluate(f"() => {{ {KEEP_SENDING} }}")
            await arrived(held)
            await session.set_locale("fr-CA")
            assert old.is_closed()
            settle = await settle_of(session, session.navigate("/lightning/page/home"))
            assert settle["settled"], settle

    run_cases(new_locale)


@pytest.mark.browser
def test_settle_does_not_wait_for_the_requests_of_a_frame_that_is_gone():
    async def frame_removed():
        async with hold_session("framed") as (session, held):
            await arrived(held)
            settle = await settle_of(session, click(session, "Remove"))
            assert len(session.page.frames) == 1
            assert settle["settled"], settle

    async def page_left():
        async with hold_session("framed") as (session, held):
            await arrived(held)
            settle = await settle_of(session, session.navigate("/lightning/page/home"))
            assert len(session.page.frames) == 1
            assert settle["settled"], settle

    run_cases(frame_removed, page_left)


@pytest.mark.browser
def test_a_request_of_a_page_left_for_another_site_costs_one_settle_at_the_cap():
    async def other_site():
        async with hold_session() as (session, held):
            await session.page.evaluate("() => { fetch('/hold?left') }")
            await arrived(held)
            other = session.page.url.replace("127.0.0.1", "localhost")
            first = await settle_of(session, session.navigate(other))
            assert session.page.url == other
            second = await settle_of(session, click(session, "Go"))
            assert (first["settled"], first.get("waiting_for")) == (False, ["requests"]), first
            assert second["settled"], second

    run_cases(other_site)


@pytest.mark.browser
def test_settle_waits_for_the_requests_of_the_page_and_its_frames():
    async def save():
        async with hold_session() as (session, held):
            settle = await waits_until_released(session, held, click(session, "Save"))
            assert settle["settled"] and await session.page.inner_text("#state") == "Saved", settle

    async def push_state():
        async with hold_session() as (session, held):
            settle = await waits_until_released(session, held, click(session, "Push"))
            assert session.page.url.endswith("/lightning/page/pushed")
            assert settle["settled"] and await session.page.inner_text("#state") == "Saved", settle

    async def frame_of_another_site():
        async with hold_session("framed") as (session, held):
            settle = await waits_until_released(session, held, click(session, "Go"))
            assert len(session.page.frames) == 2
            assert settle["settled"], settle

    run_cases(save, push_state, frame_of_another_site)


@pytest.mark.browser
def test_a_request_sent_shortly_before_the_cap_is_still_waited_for_by_the_next_settle():
    async def young_request():
        async with hold_session() as (session, held):
            await session.page.evaluate("(ms) => { fetch('/hold?old'); setTimeout(() => save('/hold?young'), ms) }",
                                        (CAP_S - 1.5) * 1000)
            first = await settle_of(session, click(session, "Go"))
            assert (first["settled"], first.get("waiting_for")) == (False, ["requests"]), first
            assert [r["method"] for r in first["requests"]] == ["GET", "POST"], first
            second = await waits_until_released(session, held, click(session, "Go"))
            assert second["settled"] and await session.page.inner_text("#state") == "Saved", second

    run_cases(young_request)


@pytest.mark.browser
def test_a_settle_at_the_cap_names_the_requests_in_flight():
    async def named():
        async with hold_session() as (session, held):
            site = session.origin
            await session.page.evaluate("() => { for (let i = 0; i < 6; i++) fetch(`/hold/${i}?token=x`) }")
            capped = await settle_of(session, click(session, "Save"))
            assert capped["waiting_for"] == ["requests"], capped
            requests = capped["requests"]  # the oldest 5 of 7, without the query
            assert [(r["method"], r["url"]) for r in requests] == [("GET", f"{site}/hold/{i}") for i in range(5)]
            assert all(CAP_S <= r["age_s"] < 60 for r in requests), requests
            held.release.set()
            completed = await settle_of(session, click(session, "Go"))
            assert completed["settled"] and "requests" not in completed, completed

    run_cases(named)
