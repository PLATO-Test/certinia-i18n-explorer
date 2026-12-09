"""Lightning's DOM in a real Chromium: read_page walks open shadow roots and slots (LWC components),
and a clipped SLDS checkbox can be clicked.

Before 0.4.0 it stopped at a shadow host and showed the whole component (the Timesheet Entry
grid, the "Create from Global Projects" dialog) as one line of text, with no roles to address.
Runs a local Chromium on an inline page; skipped when Playwright's Chromium is not installed.
"""

import asyncio

import pytest

from certinia_i18n_explorer.page_js import PAGE_STATE_JS, READ_PAGE_JS

PAGE = """<!DOCTYPE html><html lang="en"><body>
<main>
  <c-timesheet></c-timesheet>
  <span style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">Assistive</span>
</main>
<script>
// as Lightning's synthetic shadow root does
ShadowRoot.prototype.getElementById = () => { throw new Error('Disallowed method "getElementById" on ShadowRoot.'); };
class Picker extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: "open"}).innerHTML = `
      <section role="dialog" aria-labelledby="h"><h2 id="h">Create from Global Projects</h2>
        <table><tr><th><span id="col">Choose a Row</span></th></tr>
          <tr><td><c-cell></c-cell></td><td>PLATO - Global Project</td></tr></table>
        <slot></slot>
      </section>`;
  }
}
// a datatable cell: its checkbox is labelled by its own label and by the picker's column header
class Cell extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: "open"}).innerHTML =
      `<input type="checkbox" aria-labelledby="own col"><span id="own">Select Item 1</span>`;
  }
}
class Timesheet extends HTMLElement {
  constructor() {
    super();
    this.style.display = "contents";
    this.attachShadow({mode: "open"}).innerHTML = `
      <div role="grid" aria-label="Timesheet"><div role="row">
        <div role="gridcell"><input type="number" aria-label="Hours Sun 6" value="7.5"></div>
      </div></div>
      <c-picker><button>Create</button></c-picker>`;
  }
}
customElements.define("c-cell", Cell);
customElements.define("c-picker", Picker);
customElements.define("c-timesheet", Timesheet);
</script></body></html>"""


def read_page_of(html: str, script: str = READ_PAGE_JS):
    playwright = pytest.importorskip("playwright.async_api")

    async def run() -> str:
        async with playwright.async_playwright() as p:
            try:
                browser = await p.chromium.launch()
            except Exception as exc:  # the browser build is not installed here
                pytest.skip(f"Chromium is not available: {exc}")
            try:
                page = await browser.new_page()
                await page.set_content(html)
                return await page.evaluate(script)
            finally:
                await browser.close()

    return asyncio.run(run())


def test_read_page_shows_the_controls_inside_shadow_roots_and_slots():
    text = read_page_of(PAGE)
    assert 'grid "Timesheet"' in text
    assert 'spinbutton "Hours Sun 6" type=number value="7.5"' in text
    assert 'dialog "Create from Global Projects" (open)' in text  # aria-labelledby inside the shadow root
    # labelled by an id in its host's tree: Lightning's synthetic shadow DOM resolves it, and so does
    # Playwright's get_by_role there (checked live: "Select Item 1 Choose a Row")
    assert 'checkbox "Select Item 1 Choose a Row" type=checkbox unchecked' in text
    assert 'button "Create"' in text  # a light child, rendered through the picker's <slot>
    assert 'text "PLATO - Global Project"' in text
    assert 'text "Assistive" (visually hidden)' in text
    assert "(visually hidden)" not in text.replace('text "Assistive" (visually hidden)', "")


SLDS_CHECKBOX = """<!DOCTYPE html><html><body>
<div style="position:relative;width:200px;height:30px">
  <input type="checkbox" id="c" aria-label="Select Item 1"
         style="position:absolute;width:1px;height:1px;clip:rect(0 0 0 0);overflow:hidden;margin:0">
  <div style="position:absolute;inset:0;background:#eee">faux checkbox</div>
</div></body></html>"""


def test_a_clipped_slds_checkbox_is_clicked_through_the_dom():
    playwright = pytest.importorskip("playwright.async_api")
    from certinia_i18n_explorer.browser import click_control

    async def run() -> bool:
        async with playwright.async_playwright() as p:
            try:
                browser = await p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium is not available: {exc}")
            try:
                page = await browser.new_page()
                await page.set_content(SLDS_CHECKBOX)
                box = page.get_by_role("checkbox", name="Select Item 1")
                with pytest.raises(Exception, match="Timeout"):  # what the agent got before 0.4.0
                    await box.click(timeout=1000)
                await click_control(box, "checkbox")
                return await box.is_checked()
            finally:
                await browser.close()

    assert asyncio.run(run()) is True


def test_a_dialog_inside_a_shadow_root_counts_as_open():
    state = read_page_of(PAGE, PAGE_STATE_JS)
    assert state["dialog_open"] is True and state["dialogs"] == ["section"]



NAMED = """<!DOCTYPE html><html><body>
<input type="checkbox" aria-label="Select Item 1 Choose a Row">
<input type="checkbox" aria-label="Select Item 10 Choose a Row">
<button>Save</button></body></html>"""


def test_a_name_that_is_part_of_the_accessible_name_still_locates():
    playwright = pytest.importorskip("playwright.async_api")
    from certinia_i18n_explorer.browser import BrowserSession, Target
    from certinia_i18n_explorer.browser import ToolError
    from certinia_i18n_explorer.texts import load_texts

    async def run() -> list[str]:
        async with playwright.async_playwright() as p:
            try:
                browser = await p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium is not available: {exc}")
            try:
                session = BrowserSession(base_url="https://site.example", messages=load_texts())
                session.page = await browser.new_page()
                await session.page.set_content(NAMED)
                found = await session.locate(Target(role="checkbox", name="Select Item 1 Choose a Row"))
                loose = await session.locate(Target(role="checkbox", name="Select Item 10"))
                out = [await found.get_attribute("aria-label"), await loose.get_attribute("aria-label")]
                for target in (Target(role="checkbox", name="Select Item 1"), Target(role="button", name="Cancel")):
                    try:
                        await session.locate(target)
                    except ToolError as exc:
                        out.append(str(exc))
                return out
            finally:
                await browser.close()

    exact, loose, several, none = asyncio.run(run())
    assert (exact, loose) == ("Select Item 1 Choose a Row", "Select Item 10 Choose a Row")
    assert several.startswith("2 matches for checkbox") and none.startswith("no match for button")


# Bryntum's tree grid, as seen live on 2026-12-08: layers of unnamed role="presentation" wrappers, a header
# whose visible text sits in a named presentation, and a selected row marked only by aria-selected.
BRYNTUM = """<!DOCTYPE html><html><body>
<div role="treegrid"><div role="presentation"><div role="presentation">
  <div role="row"><div role="columnheader" aria-label="Monday, December 7 column.">
    <div role="presentation">Mon 7</div><div role="presentation"></div></div></div>
  <div role="presentation"><div role="rowgroup">
    <div role="row"><div role="gridcell">Analysis</div><div role="gridcell"></div></div>
    <div role="row" aria-selected="true"><div role="gridcell">Design and Execution</div></div>
  </div></div>
  <div role="presentation" tabindex="0"></div>
</div></div></div>
<div role="checkbox" aria-checked="mixed" aria-label="Toggle selection of entire dataset"></div>
<div role="checkbox" aria-checked="false" aria-label="Toggle row"></div>
</body></html>"""


def test_read_page_drops_empty_wrappers_and_shows_the_selected_row():
    assert read_page_of(BRYNTUM).splitlines() == [
        "- treegrid",  # two empty wrappers gone, their content in their place
        "  - row",
        '    - columnheader "Monday, December 7 column."',
        '      - presentation "Mon 7"',  # a wrapper with text stays; the empty one next to it is gone
        "  - rowgroup",
        "    - row",
        '      - gridcell "Analysis"',
        "      - gridcell",  # an empty cell stays
        "    - row selected",
        '      - gridcell "Design and Execution"',
        "  - presentation",  # focusable: kept
        '- checkbox "Toggle selection of entire dataset" mixed',
        '- checkbox "Toggle row" unchecked',
    ]


def test_the_browser_locale_follows_the_pass():
    """navigator.language and the Accept-Language header: en-US first, then the target; no fixed fr-CA."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from certinia_i18n_explorer.browser import BrowserSession, SetupError
    from certinia_i18n_explorer.texts import load_texts

    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Accept-Language", ""))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body>ok</body></html>")

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_port}/"

    async def run() -> list[str]:
        session = BrowserSession(base_url=url, messages=load_texts())
        try:
            await session.start()
        except SetupError as exc:
            pytest.skip(f"Chromium is not available: {exc}")
        try:
            out = []
            for locale in (None, "de-DE", "zh-CN"):
                if locale:
                    await session.set_locale(locale)
                await session.page.goto(url)
                out.append(await session.page.evaluate("navigator.language"))
            return out
        finally:
            await session.close()

    try:
        languages = asyncio.run(run())
    finally:
        httpd.shutdown()
    assert languages == ["en-US", "de-DE", "zh-CN"]
    assert seen == ["en-US", "de-DE", "zh-CN"]  # the whole header: what the report calls the browser locale
