"""Lightning's DOM in a real Chromium: read_page walks open shadow roots and slots (LWC components),
and a clipped SLDS checkbox can be clicked.

Before 0.4.0 it stopped at a shadow host and showed the whole component (the Timesheet Entry
grid, the "Create from Global Projects" dialog) as one line of text, with no roles to address.
Runs a local Chromium on an inline page: the build the server launches (`channel="chromium"`, the one the
SessionStart hook installs). A missing build fails the tests; it does not skip them.
"""

import asyncio
import time

import pytest
from playwright.async_api import async_playwright

from certinia_i18n_explorer.page_js import PAGE_STATE_JS, READ_PAGE_JS

pytestmark = pytest.mark.browser


async def launch(p):
    """The server's Chromium build (browser.BrowserSession.start), not Playwright's default headless shell."""
    return await p.chromium.launch(channel="chromium")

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
          <tr><td><c-cell></c-cell></td><td>Example - Global Project</td></tr></table>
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

    async def run() -> str:
        async with async_playwright() as p:
            browser = await launch(p)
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
    assert 'text "Example - Global Project"' in text
    assert 'text "Assistive" (visually hidden)' in text
    assert "(visually hidden)" not in text.replace('text "Assistive" (visually hidden)', "")


SLDS_CHECKBOX = """<!DOCTYPE html><html><body>
<div style="position:relative;width:200px;height:30px">
  <input type="checkbox" id="c" aria-label="Select Item 1"
         style="position:absolute;width:1px;height:1px;clip:rect(0 0 0 0);overflow:hidden;margin:0">
  <div style="position:absolute;inset:0;background:#eee">faux checkbox</div>
</div></body></html>"""


def test_a_clipped_slds_checkbox_is_clicked_through_the_dom():
    from certinia_i18n_explorer.browser import click_control

    async def run() -> tuple[bool, float]:
        async with async_playwright() as p:
            browser = await launch(p)
            try:
                page = await browser.new_page()
                await page.set_content(SLDS_CHECKBOX)
                box = page.get_by_role("checkbox", name="Select Item 1")
                with pytest.raises(Exception, match="Timeout"):  # what the agent got before 0.4.0
                    await box.click(timeout=1000)
                began = time.monotonic()
                await click_control(box, "checkbox")
                return await box.is_checked(), time.monotonic() - began
            finally:
                await browser.close()

    checked, seconds = asyncio.run(run())
    assert checked is True
    assert seconds < 3  # the first try waits 1 s, not ACTION_TIMEOUT_MS (5 s)


def test_a_dialog_inside_a_shadow_root_counts_as_open():
    state = read_page_of(PAGE, PAGE_STATE_JS)
    assert state["dialog_open"] is True and state["dialogs"] == ["section"]
    assert state["dialog_titles"] == ["Create from Global Projects"]



NAMED = """<!DOCTYPE html><html><body>
<input type="checkbox" aria-label="Select Item 1 Choose a Row">
<input type="checkbox" aria-label="Select Item 10 Choose a Row">
<button>Save</button></body></html>"""


def test_a_name_that_is_part_of_the_accessible_name_still_locates():
    from certinia_i18n_explorer.browser import BrowserSession, Org, Target
    from certinia_i18n_explorer.browser import ToolError
    from certinia_i18n_explorer.texts import load_texts

    async def run() -> list[str]:
        async with async_playwright() as p:
            browser = await launch(p)
            try:
                session = BrowserSession(base_url="https://example.my.salesforce.com/lightning/page/home", messages=load_texts(),
                                         org=Org.from_instance_url("https://example.my.salesforce.com"))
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


MODAL = """<!doctype html><body>
<main aria-hidden="true"><button>Delete</button></main>
<section role=dialog aria-modal=true aria-label="Confirm"><button>Delete</button><button>Cancel</button></section></body>"""


def test_the_controls_behind_a_modal_that_the_page_marks_aria_hidden_are_not_counted():
    """Backs the click description's note on index: read_page lists both Delete buttons, the role locator one."""
    async def run() -> tuple[int, int]:
        async with async_playwright() as p:
            browser = await launch(p)
            try:
                page = await browser.new_page()
                await page.set_content(MODAL)
                return (await page.get_by_role("button", name="Delete").count(),
                        await page.get_by_role("button", name="Delete", include_hidden=True).count())
            finally:
                await browser.close()

    assert asyncio.run(run()) == (1, 2)


SLOTTED_TITLE = """<!DOCTYPE html><html><body>
<c-modal><button aria-label="Cancel and close"></button><h1>Submit Timecards</h1><p>1 timecards will be submitted</p></c-modal>
<script>
class Modal extends HTMLElement {
  constructor() { super(); this.attachShadow({mode: "open"}).innerHTML = `<section role="dialog"><slot></slot></section>`; }
}
customElements.define("c-modal", Modal);
</script></body></html>"""


def test_the_title_of_a_dialog_without_a_name_is_its_slotted_heading():
    state = read_page_of(SLOTTED_TITLE, PAGE_STATE_JS)
    assert state["dialogs"] == ["section"] and state["dialog_titles"] == ["Submit Timecards"]
