"""Hours in an editable grid with the agent's own tools: a cell addressed by row + column.

The page imitates Certinia's Timesheet Entry grid (a Bryntum tree grid inside an LWC component),
as seen live on 2026-12-08: column headers carry `aria-colindex` and show "Mon 7" (their
accessible name is a long "Monday, December 7 column. ..."); an hour cell has the same
`aria-colindex`, no name of its own until it has focus, and shows "0.00"; the assignment row's
cells are read only; the footer row has `data-column` but no `aria-colindex`. Enter on a focused
task cell opens an editor (an <input>) inside the cell, labelled with the day; Enter in it commits
and opens the editor of the next row's cell of that day (run 20261208-105117), Escape cancels;
typing on the cell itself does nothing. Letters do not enter the editor (live, `fill "abc"` left
8.00 in it). A value above 24 is refused with the editor left open: a stand-in for a validation
refusal, not seen live. Every record is drawn twice, in the normal and the right subgrid, with the same
`aria-rowindex` (live also the same `data-id`); a selected record has `aria-selected` on both rows
(probe 2026-12-08, brief 10). A plain table (no `aria-colindex`) is addressed by the header's
position. Driven through Explorer.call, as the agent calls the tools. Needs Chromium.
"""

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from certinia_i18n_explorer import server as server_module
from certinia_i18n_explorer.browser import Org
from certinia_i18n_explorer.server import Explorer

pytest.importorskip("playwright.async_api")

GRID = r"""<!doctype html><html lang=en><title>Home | Salesforce</title>
<style>.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
[role=row]{display:flex}[role=gridcell],[role=columnheader]{width:90px;min-height:20px}</style>
<body><main><c-time-entry></c-time-entry>
<table><tr><th scope=col>Item</th><th scope=col>Qty</th></tr><tr><td>Alpha</td><td data-testid=qty-alpha>3</td></tr>
<tr><td>Beta</td><td data-testid=qty-beta>4</td></tr><tr><td>Gamma</td><td><input aria-label="Gamma quantity" value="1"></td></tr></table></main>
<script>
const DAYS = [["Sun 6", "Sunday, December 6"], ["Mon 7", "Monday, December 7"], ["Tue 8", "Tuesday, December 8"],
  ["Wed 9", "Wednesday, December 9"], ["Thu 10", "Thursday, December 10"], ["Fri 11", "Friday, December 11"],
  ["Sat 12", "Saturday, December 12"]];
const ROWS = [["Assignment", "AI Test Tool Pilot - Alex Hotvianskyi", false],
  ["Project Task", "Analysis", true], ["Project Task", "Design and Execution", true]];
class TimeEntry extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({mode: "open"});
    const head = DAYS.map(([short, long], i) =>
      `<div role=columnheader aria-colindex=${i + 2} aria-label="${long} column. SPACE for context menu, ENTER to sort.">` +
      `<div>${short}</div><div></div></div>`).join("");
    const rows = ROWS.map(([kind, name, editable], r) =>
      `<div role=row aria-rowindex=${r + 2}><div role=gridcell aria-colindex=1 tabindex=-1>` +
      `<input type=checkbox aria-label="Select row"><span class=sr>${kind}</span><a href="#">${name}</a></div>` +
      DAYS.map(([short], i) => `<div role=gridcell aria-colindex=${i + 2} tabindex=-1 data-day="${short}"` +
        ` class="${editable ? "edit" : "sum"}">0.00</div>`).join("") + "</div>").join("");
    // Bryntum's right subgrid: the same records again (same aria-rowindex), with an actions cell only
    const twins = ROWS.map((_, r) => `<div role=row aria-rowindex=${r + 2}><div role=gridcell>` +
      `<button>View Additional Actions</button></div></div>`).join("");
    const foot = DAYS.map(([short]) => `<div role=gridcell data-day="${short}">0.00</div>`).join("");
    root.innerHTML = `<div role=region><div role=treegrid aria-rowcount=5>` +
      `<div role=row aria-rowindex=1><div role=columnheader aria-colindex=1 ` +
      `aria-label="Work column. SPACE for context menu, ENTER to sort"><div>Work</div></div>${head}</div>` +
      `<div role=rowgroup aria-label="normal subgrid">${rows}</div>` +
      `<div role=rowgroup aria-label="right subgrid">${twins}</div>` +
      `<div role=row class=footer>${foot}</div></div></div>`;
    const sum = (day) => [...root.querySelectorAll(`.edit[data-day="${day}"]`)]
      .reduce((s, c) => s + parseFloat(c.textContent || "0"), 0).toFixed(2);
    for (const box of root.querySelectorAll("input[type=checkbox]")) {
      box.addEventListener("change", () => {
        const index = box.closest("[role=row]").getAttribute("aria-rowindex");
        for (const row of root.querySelectorAll(`[role=row][aria-rowindex="${index}"]`))
          row.setAttribute("aria-selected", String(box.checked));
      });
    }
    // Enter on a cell opens its editor; Enter in the editor commits (above 24 is refused: the editor
    // stays open) and, as in Bryntum, opens the editor of the next row's cell of that day; Escape
    // cancels. Text that is not a number does not enter the field: it keeps its last value.
    const openEditor = (cell) => {
      const old = cell.textContent;
      cell.innerHTML = `<div class=editor><label><span class=sr>${cell.dataset.day}</span>` +
        `<input value="${old}"></label></div>`;
      const input = cell.querySelector("input");
      let last = old;
      input.addEventListener("input", () => {
        if (/^\s*-?\d*([.,]\d*)?\s*$/.test(input.value)) last = input.value; else input.value = last;
      });
      input.focus();
      input.select();
      input.addEventListener("keydown", (k) => {
        if (k.key !== "Enter" && k.key !== "Escape") return;
        k.stopPropagation();
        if (k.key === "Enter" && parseFloat(input.value.replace(",", ".")) > 24) return;
        cell.textContent = k.key === "Enter" ? (parseFloat(input.value.replace(",", ".")) || 0).toFixed(2) : old;
        for (const total of root.querySelectorAll(`.sum[data-day="${cell.dataset.day}"], .footer [data-day="${cell.dataset.day}"]`))
          total.textContent = sum(cell.dataset.day);
        const column = [...root.querySelectorAll(`.edit[data-day="${cell.dataset.day}"]`)];
        const next = k.key === "Enter" ? column[column.indexOf(cell) + 1] : null;
        if (next) openEditor(next); else cell.focus();
      });
    };
    for (const cell of root.querySelectorAll("[role=gridcell][tabindex]")) {
      cell.addEventListener("focus", () => { if (cell.dataset.day) cell.setAttribute("aria-label", cell.dataset.day); });
      cell.addEventListener("blur", () => cell.removeAttribute("aria-label"));
      cell.addEventListener("keydown", (e) => {
        if (e.target === cell && e.key === "Enter" && cell.classList.contains("edit")) openEditor(cell);
      });
    }
  }
}
customElements.define("c-time-entry", TimeEntry);
</script></body></html>"""


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/secur/frontdoor.jsp":
            body = "<!doctype html><script>location.replace('/lightning/page/home')</script>"
        elif path == "/lightning/page/home":
            body = GRID
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def site(tmp_path, monkeypatch):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}"
    org = Org(name="local", hosts=frozenset({"127.0.0.1"}), origin=url, scheme="http", port=port)
    monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(server_module, "salesforce", lambda opts: (
        url + "/lightning/page/home", org, lambda: url + "/secur/frontdoor.jsp?otp=x"))
    yield url
    httpd.shutdown()
    httpd.server_close()


def text_of(result) -> str:
    return "\n".join(block.text for block in result.content if block.type == "text")


def cell(row, column, **extra):
    return {"target": {"row": row, "column": column, **extra}}


def calls(steps):
    """Run (tool, arguments) steps in one run; return the result texts and whether each was an error."""
    async def scenario():
        explorer = Explorer()
        started = await explorer.call("start_run", {"arguments": "--role staff --max-tool-calls 150"})
        assert not started.is_error, text_of(started)
        out = []
        for tool, args in steps:
            result = await explorer.call(tool, args)
            out.append((text_of(result), result.is_error))
        await explorer.close()
        return out
    return asyncio.run(scenario())


def test_hours_go_into_the_grid_with_one_fill_per_cell(site):
    days = ["Mon 7", "Tue 8", "Wed 9", "Thu 10", "Fri 11"]
    steps = [("fill", {**cell("Design and Execution", "Mon 7"), "value": "3"})]  # a neighbour that is not 0
    steps += [("fill", {**cell("Analysis", day), "value": "8"}) for day in days]
    steps += [("inspect", cell("Design and Execution", day)) for day in days]
    steps += [("inspect", cell("AI Test Tool Pilot", "Mon 7")),
              ("inspect", cell("Analysis", "Sun 6")),
              ("read_page", {})]
    out = calls(steps)
    for (text, error), day in zip(out[1:6], days):
        assert not error and (f'filled cell row "Analysis" column "{day}" with "8" and pressed Enter · '
                              'cell now "8.00"') in text, text
    assert 'Analysis" · "0.00" · "8.00" · "8.00" · "8.00" · "8.00" · "8.00" · "0.00"' \
        in out[5][0], out[5][0]
    # Enter opened the next row's editor each time; it was cancelled, so the neighbours kept their values
    assert 'text "3.00"' in out[6][0], out[6][0]
    for text, _ in out[7:11]:
        assert 'text "0.00"' in text, text
    assert 'text "11.00"' in out[11][0]  # the assignment row sums its tasks
    assert 'text "0.00"' in out[12][0]  # Sunday stays empty
    assert out[13][0].count("textbox") == 1  # every editor is closed (the one left is the plain table's field)


def test_fill_on_the_last_row_with_a_comma(site):
    out = calls([("fill", {**cell("Design and Execution", "Mon 7"), "value": "2,5"}),
                 ("inspect", cell("Design and Execution", "Mon 7")), ("read_page", {})])
    assert 'with "2,5" and pressed Enter · cell now "2.50"' in out[0][0], out[0][0]
    assert 'text "2.50"' in out[1][0]
    assert out[2][0].count("textbox") == 1


def test_a_refused_value_is_cancelled_and_said(site):
    out = calls([("fill", {**cell("Analysis", "Mon 7"), "value": "30"}),
                 ("inspect", cell("Analysis", "Mon 7")), ("read_page", {})])
    text, error = out[0]
    assert not error and text.startswith('not accepted: after Enter the editor of cell row "Analysis" '
                                         'column "Mon 7" stayed open with "30"'), text
    assert 'text "0.00"' in out[1][0]
    assert out[2][0].count("textbox") == 1


def test_a_value_the_field_does_not_take_is_said(site):
    ((text, error),) = calls([("fill", {**cell("Analysis", "Mon 7"), "value": "abc"})])
    assert not error and ('filled cell row "Analysis" column "Mon 7": asked for "abc", the field held "0.00" '
                          '(it did not take the value as typed); pressed Enter · cell now "0.00"') in text, text


def test_a_read_only_cell_opens_no_editor(site):
    ((text, error),) = calls([("fill", {**cell("AI Test Tool Pilot", "Mon 7"), "value": "8"})])
    assert error and 'no editor opened in cell row "AI Test Tool Pilot" column "Mon 7"' in text, text


def test_a_cell_with_its_own_field_is_filled_without_opening_an_editor(site):
    ((text, error),) = calls([("fill", {**cell("Gamma", "Qty"), "value": "7"})])
    assert not error and 'filled cell row "Gamma" column "Qty" with "7" and pressed Enter' in text, text


def test_the_step_by_step_flow_still_works_and_escape_cancels(site):
    out = calls([("click", cell("Analysis", "Mon 7")), ("press", {"key": "Enter"}),
                 ("fill", {"target": {"role": "textbox", "name": "Mon 7"}, "value": "5"}),
                 ("press", {"key": "Escape"}), ("inspect", cell("Analysis", "Mon 7"))])
    assert 'value now "5"' in out[2][0]
    assert 'text "0.00"' in out[-1][0], out[-1][0]


def test_a_selected_record_reads_as_one_row(site):
    box = {"target": {"role": "checkbox", "name": "Select row", "index": 2}}
    out = calls([("click", box), ("read_page", {}), ("click", cell("Analysis", "Mon 7")), ("click", box)])
    assert 'selected rows now (1): "Design and Execution"' in out[0][0], out[0][0]
    selected = [line.strip() for line in out[1][0].splitlines() if "selected" in line]
    assert selected == ["- row selected", '- row selected (continues row "Design and Execution")'], selected
    assert '- row (continues row "Analysis")' in out[1][0]
    assert "selected rows" not in out[2][0]  # a click that changes no selection says nothing of it
    assert "selected rows now: none" in out[3][0], out[3][0]


def test_a_cell_can_be_pressed_directly_and_the_column_found_by_its_accessible_name(site):
    out = calls([("press", {"key": "Enter", **cell("Design and Execution", "Monday, December 7")}),
                 ("fill", {"target": {"role": "textbox", "name": "Mon 7"}, "value": "2,5"}),
                 ("press", {"key": "Enter"}), ("inspect", cell("Design and Execution", "Mon 7"))])
    assert 'text "2.50"' in out[-1][0], out


@pytest.mark.parametrize("target, message", [
    (cell("Project Task", "Mon 7"), '2 matches for row "Project Task", pass index'),
    (cell("Analysis", "Mon 99"), 'no match for column "Mon 99"'),
    (cell("Nothing here", "Mon 7"), 'no match for row "Nothing here"'),
    (cell("Analysis", "Mon 7", index=3), 'no match for cell row "Analysis" column "Mon 7" index 3'),
    ({"target": {"row": "Analysis"}}, 'a cell is addressed by row and column together, got cell row "Analysis" column ""'),
])
def test_a_cell_that_cannot_be_found_says_why(site, target, message):
    ((text, _),) = calls([("click", target)])
    assert message in text, text


def test_index_picks_one_of_several_rows(site):
    out = calls([("inspect", cell("Project Task", "Mon 7", index=1)),
                 ("inspect", cell("Project Task", "Work", index=1))])
    assert 'text "0.00"' in out[0][0]
    assert "Design and Execution" in out[1][0]


def test_a_plain_table_is_addressed_by_the_header_position(site):
    out = calls([("inspect", cell("Alpha", "Qty")), ("inspect", cell("Beta", "Qty"))])
    assert '"data-testid": "qty-alpha"' in out[0][0], out[0][0]
    assert '"data-testid": "qty-beta"' in out[1][0], out[1][0]
