"""Hours in an editable grid with the agent's own tools: a cell addressed by row + column.

The page imitates Certinia's Timesheet Entry grid (a Bryntum tree grid inside an LWC component),
as seen live on 2026-12-08: column headers carry `aria-colindex` and show "Mon 7" (their
accessible name is a long "Monday, December 7 column. ..."); an hour cell has the same
`aria-colindex`, no name of its own until it has focus, and shows "0.00"; the assignment row's
cells are read only; the footer row has `data-column` but no `aria-colindex`. Enter on a focused
task cell opens a text editor inside the cell, labelled with the day; Enter in it commits, Escape
cancels; typing on the cell itself does nothing. A plain table (no `aria-colindex`) is addressed by
the header's position. Driven through Explorer.call, as the agent calls the tools. Needs Chromium.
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
<tr><td>Beta</td><td data-testid=qty-beta>4</td></tr></table></main>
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
      `<span class=sr>${kind}</span><a href="#">${name}</a></div>` +
      DAYS.map(([short], i) => `<div role=gridcell aria-colindex=${i + 2} tabindex=-1 data-day="${short}"` +
        ` class="${editable ? "edit" : "sum"}">0.00</div>`).join("") + "</div>").join("");
    const foot = DAYS.map(([short]) => `<div role=gridcell data-day="${short}">0.00</div>`).join("");
    root.innerHTML = `<div role=region><div role=treegrid aria-rowcount=5>` +
      `<div role=row aria-rowindex=1><div role=columnheader aria-colindex=1 ` +
      `aria-label="Work column. SPACE for context menu, ENTER to sort"><div>Work</div></div>${head}</div>` +
      `<div role=rowgroup>${rows}</div><div role=row class=footer>${foot}</div></div></div>`;
    const sum = (day) => [...root.querySelectorAll(`.edit[data-day="${day}"]`)]
      .reduce((s, c) => s + parseFloat(c.textContent || "0"), 0).toFixed(2);
    for (const cell of root.querySelectorAll("[role=gridcell][tabindex]")) {
      cell.addEventListener("focus", () => { if (cell.dataset.day) cell.setAttribute("aria-label", cell.dataset.day); });
      cell.addEventListener("blur", () => cell.removeAttribute("aria-label"));
      cell.addEventListener("keydown", (e) => {
        if (e.target !== cell || e.key !== "Enter" || !cell.classList.contains("edit")) return;
        const old = cell.textContent;
        cell.innerHTML = `<div class=editor><label><span class=sr>${cell.dataset.day}</span>` +
          `<input type=text value="${old}"></label></div>`;
        const input = cell.querySelector("input");
        input.focus();
        input.select();
        input.addEventListener("keydown", (k) => {
          if (k.key !== "Enter" && k.key !== "Escape") return;
          k.stopPropagation();
          const value = k.key === "Enter" ? (parseFloat(input.value.replace(",", ".")) || 0).toFixed(2) : old;
          cell.textContent = value;
          for (const total of root.querySelectorAll(`.sum[data-day="${cell.dataset.day}"], .footer [data-day="${cell.dataset.day}"]`))
            total.textContent = sum(cell.dataset.day);
          cell.focus();
        });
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
        started = await explorer.call("start_run", {"arguments": "--role resource --max-tool-calls 150"})
        assert not started.is_error, text_of(started)
        out = []
        for tool, args in steps:
            result = await explorer.call(tool, args)
            out.append((text_of(result), result.is_error))
        await explorer.close()
        return out
    return asyncio.run(scenario())


def test_hours_go_into_the_grid_with_click_enter_fill_enter(site):
    days = ["Mon 7", "Tue 8", "Wed 9", "Thu 10", "Fri 11"]
    steps = []
    for day in days:
        steps += [("click", cell("Analysis", day)),
                  ("press", {"key": "Enter"}),  # the focused cell opens its editor
                  ("fill", {"target": {"role": "textbox", "name": day}, "value": "8"}),
                  ("press", {"key": "Enter"})]  # commit
    steps += [("inspect", cell("Analysis", day)) for day in days]
    steps += [("inspect", cell("Design and Execution", "Mon 7")),
              ("inspect", cell("AI Test Tool Pilot", "Fri 11")),
              ("inspect", cell("Analysis", "Sun 6")),
              ("read_page", {})]
    out = calls(steps)
    for text, error in out[:20]:
        assert not error and "error" not in text and "no match" not in text, text
    assert 'value now "8"' in out[2][0]
    for text, _ in out[20:25]:
        assert 'text "8.00"' in text, text
    assert 'text "0.00"' in out[25][0]  # the other task row is untouched
    assert 'text "8.00"' in out[26][0]  # the assignment row sums its tasks
    assert 'text "0.00"' in out[27][0]  # Sunday stays empty
    assert "textbox" not in out[28][0]  # every editor is closed


def test_escape_cancels_the_editor(site):
    out = calls([("click", cell("Analysis", "Mon 7")), ("press", {"key": "Enter"}),
                 ("fill", {"target": {"role": "textbox", "name": "Mon 7"}, "value": "5"}),
                 ("press", {"key": "Escape"}), ("inspect", cell("Analysis", "Mon 7"))])
    assert 'text "0.00"' in out[-1][0], out[-1][0]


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
