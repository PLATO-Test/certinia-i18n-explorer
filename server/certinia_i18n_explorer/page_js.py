"""JavaScript evaluated by the harness, never by the agent.

The agent has no JavaScript tool; these functions only implement read_page, inspect
and page_info, and record page state (testids, open dialogs, form fill status) for
the trajectory and coverage. Only the last three (ORG_INIT_JS, SETTLE_JS, TAKE_TOASTS_JS)
are specific to Salesforce Lightning; the browser uses them in a Salesforce run only.
"""

# Grid rows, for read_page and the selection line. Bryntum draws a record as one row element per
# subgrid, all with the same data-id (the record's Id) and aria-rowindex; the twin in the right subgrid
# has no text of its own. rowKey: the record of a row in its grid (null for a row of neither).
# rowLabel: the text of its first link (a task, an assignment), else of its first cell with text.
ROW_HELPERS_JS = r"""
  const rowGrid = (row) => row.closest("[role=grid], [role=treegrid], table") || row.getRootNode();
  const rowKey = (row) => row.getAttribute("data-id") || row.getAttribute("aria-rowindex");
  const rowLabel = (row) => {
    const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
    const link = row.querySelector("a[href]");
    if (link && clean(link.innerText)) return clean(link.innerText).slice(0, 80);
    for (const cell of row.querySelectorAll("[role=gridcell], [role=cell], [role=rowheader], td, th")) {
      const t = clean(cell.innerText);
      if (t) return t.slice(0, 80);
    }
    return "";
  };
"""

# read_page: the visible content as an indented, accessibility-style tree.
READ_PAGE_JS = r"""
() => {
  const NOTABLE_TAGS = new Set(["A","BUTTON","INPUT","SELECT","TEXTAREA","IMG","H1","H2","H3",
    "H4","H5","H6","DIALOG","FORM","NAV","MAIN","HEADER","FOOTER","ASIDE","TABLE","SVG","IFRAME"]);
  const NAME_FROM_CONTENT = new Set(["link","button","heading","tab","menuitem","option","cell",
    "columnheader","rowheader","switch","checkbox","radio","treeitem","tooltip"]);
  const NOTABLE_SELECTOR = "a[href],button,input,select,textarea,img,h1,h2,h3,h4,h5,h6,dialog," +
    "form,nav,main,header,footer,aside,table,svg,iframe,[data-testid],[role],[aria-label],[lang],[aria-hidden='true']";
  const htmlLang = (document.documentElement.getAttribute("lang") || "").toLowerCase();
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const q = (s) => JSON.stringify(s);
  // a later row of a record already printed (Bryntum's subgrid twin) says which row it continues,
  // so a selected record reads as one
__ROW_HELPERS__
  const printedRows = new Map();  // grid -> record key -> label of the record's first printed row
  function continuesRow(el) {
    const key = rowKey(el);
    if (key === null) return null;
    const grid = rowGrid(el);
    if (!printedRows.has(grid)) printedRows.set(grid, new Map());
    const rows = printedRows.get(grid);
    if (rows.has(key)) return rows.get(key);
    rows.set(key, rowLabel(el));
    return null;
  }

  // The rendered (composed) tree: an open shadow root instead of the host's light children, and at a
  // <slot> the nodes assigned to it (else its fallback content). Lightning's LWC components live there.
  function kids(el) {
    if (el.shadowRoot) return [...el.shadowRoot.childNodes];
    if (el.tagName === "SLOT") {
      const assigned = el.assignedNodes({flatten: true});
      return assigned.length ? assigned : [...el.childNodes];
    }
    return [...el.childNodes];
  }
  // Does the rendered subtree hold a notable element? (querySelector stops at shadow roots.)
  const deepCache = new Map();
  function hasNotable(el) {
    if (deepCache.has(el)) return deepCache.get(el);
    let found = false;
    for (const node of kids(el)) {
      if (node.nodeType === Node.ELEMENT_NODE && (node.matches(NOTABLE_SELECTOR) || hasNotable(node))) {
        found = true;
        break;
      }
    }
    deepCache.set(el, found);
    return found;
  }
  // The element with this id in the element's own tree, else in the trees of its hosts, up to the
  // document: so read_page names a control as Playwright's get_by_role does (a Lightning datatable
  // checkbox is labelled by its cell and by the column header of the datatable's own shadow root).
  // Not getElementById: Lightning's synthetic shadow root throws 'Disallowed method "getElementById"'.
  function byId(el, id) {
    for (let root = el.getRootNode(); root; root = root.host ? root.host.getRootNode() : null) {
      if (root === document) return document.getElementById(id);
      try {
        const found = root.querySelector(`[id="${CSS.escape(id)}"]`);
        if (found) return found;
      } catch (e) { /* try the next tree up */ }
    }
    return document.getElementById(id);
  }

  function visible(el) {
    if (el.tagName === "DIALOG" && !el.open) return false;
    // a component host or slot without a box of its own (display: contents) shows its content
    if (getComputedStyle(el).display === "contents") return true;
    if (typeof el.checkVisibility === "function" &&
        !el.checkVisibility({visibilityProperty: true, opacityProperty: true})) return false;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || cs.visibility === "collapse") return false;
    if (el.tagName === "INPUT" && (el.type || "").toLowerCase() === "hidden") return false;
    return true;
  }
  function visuallyHidden(el) {
    // the assistive-text pattern (1 px, clipped); an inline component host has no box of its own
    const r = el.getBoundingClientRect();
    if (r.width > 1 || r.height > 1) return false;
    const cs = getComputedStyle(el);
    return cs.display !== "contents" && (cs.position === "absolute" || cs.position === "fixed" ||
      cs.overflow === "hidden" || cs.clip !== "auto" || cs.clipPath !== "none");
  }
  function role(el) {
    const explicit = clean(el.getAttribute("role")).split(" ")[0];
    if (explicit) return explicit;
    const t = el.tagName;
    if (t === "A") return el.hasAttribute("href") ? "link" : "";
    if (t === "BUTTON") return "button";
    if (/^H[1-6]$/.test(t)) return "heading";
    if (t === "INPUT") {
      const ty = (el.type || "text").toLowerCase();
      return ({checkbox:"checkbox", radio:"radio", range:"slider", number:"spinbutton",
               search:"searchbox", submit:"button", button:"button", reset:"button",
               image:"button"})[ty] || "textbox";
    }
    if (t === "SELECT") return el.multiple || el.size > 1 ? "listbox" : "combobox";
    if (t === "TEXTAREA") return "textbox";
    if (t === "IMG") return el.getAttribute("alt") === "" ? "presentation" : "img";
    if (t === "DIALOG") return "dialog";
    if (t === "FORM") return "form";
    if (t === "NAV") return "navigation";
    if (t === "MAIN") return "main";
    if (t === "HEADER") return el.closest("article,aside,main,nav,section") ? "" : "banner";
    if (t === "FOOTER") return el.closest("article,aside,main,nav,section") ? "" : "contentinfo";
    if (t === "ASIDE") return "complementary";
    if (t === "TABLE") return "table";
    if (t === "SVG") return "graphics";
    if (t === "IFRAME") return "iframe";
    return "";
  }
  function name(el, r) {
    const label = el.getAttribute("aria-label");
    if (label) return clean(label);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const txt = by.split(/\s+/).map((id) => byId(el, id))
        .filter(Boolean).map((n) => clean(n.innerText || n.textContent)).join(" ");
      if (txt) return txt;
    }
    if (el.labels && el.labels.length) return clean([...el.labels].map((l) => l.innerText).join(" "));
    if (el.tagName === "IMG") return clean(el.getAttribute("alt"));
    if (el.tagName === "INPUT" && ["submit","button","reset"].includes((el.type||"").toLowerCase()))
      return clean(el.value);
    if (NAME_FROM_CONTENT.has(r)) return clean(el.innerText || el.textContent);
    if (r === "dialog" || r === "alertdialog") {
      const h = el.querySelector("h1,h2,h3,h4,h5,h6");
      if (h) return clean(h.innerText);
    }
    return clean(el.getAttribute("title"));
  }
  function attrs(el, r) {
    const out = [];
    const tid = el.getAttribute("data-testid");
    if (tid) out.push(`[testid=${tid}]`);
    if (/^H[1-6]$/.test(el.tagName)) out.push(`[level=${el.tagName[1]}]`);
    const lang = el.getAttribute("lang");
    if (lang && lang.toLowerCase() !== htmlLang) out.push(`[lang=${lang}]`);
    if (el.tagName === "A" && el.hasAttribute("href")) out.push(`-> ${el.getAttribute("href")}`);
    if (["INPUT","TEXTAREA","SELECT"].includes(el.tagName)) {
      const ty = el.tagName === "INPUT" ? (el.type || "text").toLowerCase() : el.tagName.toLowerCase();
      out.push(`type=${ty}`);
      if (el.name) out.push(`name=${q(el.name)}`);
      if (el.tagName === "SELECT") {
        const sel = el.selectedOptions && el.selectedOptions[0];
        out.push(`selected=${q(sel ? clean(sel.text) : "")}`);
        out.push(`options=[${[...el.options].map((o) => clean(o.text)).join(" | ")}]`);
      } else if (["checkbox","radio"].includes(ty)) {
        out.push(el.checked ? "checked" : "unchecked");
      } else if (!["submit","button","reset","image"].includes(ty)) {
        out.push(`value=${q(ty === "password" && el.value ? "********" : el.value)}`);
      }
      const ph = el.getAttribute("placeholder");
      if (ph) out.push(`placeholder=${q(ph)}`);
      if (el.required) out.push("required");
      if (el.disabled) out.push("disabled");
      if (el.getAttribute("aria-invalid") === "true") out.push("invalid");
      const desc = el.getAttribute("aria-describedby");
      if (desc) {
        const d = desc.split(/\s+/).map((id) => byId(el, id))
          .filter((n) => n && visible(n)).map((n) => clean(n.innerText)).filter(Boolean).join(" ");
        if (d) out.push(`description=${q(d)}`);
      }
    }
    if (el.tagName === "IMG") {
      const alt = el.getAttribute("alt");
      out.push(alt === null ? "alt=(none)" : `alt=${q(alt)}`);
      out.push(`src=${el.getAttribute("src") || ""}`);
    }
    if (el.tagName === "BUTTON" && el.disabled) out.push("disabled");
    const title = el.getAttribute("title");
    if (title && el.tagName !== "IMG") out.push(`title=${q(title)}`);
    if (el.getAttribute("aria-expanded")) out.push(`expanded=${el.getAttribute("aria-expanded")}`);
    // a selected grid row (Bryntum: aria-selected on the row), a checkbox drawn without <input>
    if (el.getAttribute("aria-selected") === "true") out.push("selected");
    const ariaChecked = el.getAttribute("aria-checked");
    if (ariaChecked && el.tagName !== "INPUT")
      out.push(({true: "checked", false: "unchecked", mixed: "mixed"})[ariaChecked] || `checked=${ariaChecked}`);
    const label = el.getAttribute("aria-label");
    if (label && !hasNotable(el) && !["INPUT","SELECT","TEXTAREA","IMG"].includes(el.tagName)) {
      // the accessible name overrides the visible text; show both
      const t = clean(el.innerText);
      if (t && t !== clean(label)) out.push(`text=${q(t)}`);
    }
    if (r === "row") {
      const first = continuesRow(el);
      if (first !== null) out.push(`(continues row ${q(first)})`);
    }
    if (r === "dialog" || r === "alertdialog") out.push("(open)");
    if (el.getAttribute("aria-hidden") === "true") out.push("(aria-hidden)");
    if (visuallyHidden(el)) out.push("(visually hidden)");
    return out.join(" ");
  }
  function notable(el) {
    if (NOTABLE_TAGS.has(el.tagName.toUpperCase())) {
      if (el.tagName === "A" && !el.hasAttribute("href") && !el.hasAttribute("data-testid")) return false;
      return true;
    }
    return el.hasAttribute("data-testid") || el.hasAttribute("role") ||
           el.getAttribute("aria-hidden") === "true" ||
           el.hasAttribute("aria-label") || (el.hasAttribute("lang") && el !== document.documentElement);
  }
  const lines = [];
  function emit(depth, text) { lines.push("  ".repeat(depth) + "- " + text); }
  function walk(el, depth) {
    if (!visible(el)) return;
    const tag = el.tagName.toUpperCase();
    if (["SCRIPT","STYLE","NOSCRIPT","TEMPLATE","HEAD","META","LINK"].includes(tag)) return;
    if (notable(el)) {
      const r = role(el);
      let n = name(el, r);
      const leaf = !hasNotable(el);
      // an element notable only for its testid, lang or label: show its own text inline
      const inline = !n && leaf && !["INPUT","SELECT","TEXTAREA","IMG","IFRAME","SVG"].includes(tag);
      if (inline) n = clean(el.innerText);
      const head = [r || tag.toLowerCase(), n ? q(n) : "", attrs(el, r)].filter(Boolean).join(" ");
      if ((r === "presentation" || r === "none") && head === r && !el.hasAttribute("tabindex")) {
        // a layout wrapper with no name, text or state (Bryntum has hundreds): show its content in its place
        if (!inline) children(el, depth, false);
        return;
      }
      emit(depth, head);
      if (inline || ["INPUT","SELECT","TEXTAREA","IMG","IFRAME","SVG"].includes(tag)) return;
      if (NAME_FROM_CONTENT.has(r) && !hasNotable(el)) return;
      children(el, depth + 1, NAME_FROM_CONTENT.has(r));
      return;
    }
    if (!hasNotable(el)) {
      const t = clean(el.innerText);
      if (t) emit(depth, `text ${q(t)}` + (visuallyHidden(el) ? " (visually hidden)" : ""));
      return;
    }
    children(el, depth, false);
  }
  function children(el, depth, textInName) {
    for (const node of kids(el)) {
      if (node.nodeType === Node.TEXT_NODE) {
        const t = clean(node.textContent);
        if (t && !textInName) emit(depth, `text ${q(t)}`);
      } else if (node.nodeType === Node.ELEMENT_NODE) {
        walk(node, depth);
      }
    }
  }
  if (document.body) children(document.body, 0, false);
  return lines.join("\n");
}
""".replace("__ROW_HELPERS__", ROW_HELPERS_JS.strip("\n"))

# inspect: box metrics, computed style and attributes of one element.
INSPECT_JS = r"""
(el) => {
  const cs = getComputedStyle(el);
  const r = el.getBoundingClientRect();
  const attrs = {};
  for (const a of el.attributes) attrs[a.name] = a.value;
  return {
    tag: el.tagName.toLowerCase(),
    text: (el.innerText || el.value || "").replace(/\s+/g, " ").trim().slice(0, 300),
    box: {x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height)},
    scrollWidth: el.scrollWidth, clientWidth: el.clientWidth,
    scrollHeight: el.scrollHeight, clientHeight: el.clientHeight,
    overflowX: cs.overflowX, overflowY: cs.overflowY,
    whiteSpace: cs.whiteSpace, textOverflow: cs.textOverflow,
    lineClamp: cs.webkitLineClamp || cs.getPropertyValue("-webkit-line-clamp") || "none",
    attributes: attrs,
  };
}
"""

# page_info: declared language and alternates.
PAGE_INFO_JS = r"""
() => ({
  lang: document.documentElement.getAttribute("lang"),
  dir: document.documentElement.getAttribute("dir") || getComputedStyle(document.documentElement).direction,
  alternates: [...document.querySelectorAll("link[rel~='alternate'][hreflang]")]
    .map((l) => ({hreflang: l.getAttribute("hreflang"), href: l.getAttribute("href")})),
})
"""

# Page state recorded after every action (trajectory and the report's coverage only): the open dialogs
# (their testid or id, and their title) and the declared language.
PAGE_STATE_JS = r"""
() => {
  const vis = (el) => {
    if (typeof el.checkVisibility === "function") return el.checkVisibility({visibilityProperty: true});
    const cs = getComputedStyle(el); return cs.display !== "none" && cs.visibility !== "hidden";
  };
  // into open shadow roots too: a Lightning modal is inside its component's shadow root
  const deepAll = (root, sel, out = []) => {
    root.querySelectorAll(sel).forEach((e) => out.push(e));
    for (const el of root.querySelectorAll("*")) if (el.shadowRoot) deepAll(el.shadowRoot, sel, out);
    return out;
  };
  const dialogs = deepAll(document, "dialog[open],[role='dialog'],[role='alertdialog'],[aria-modal='true']")
    .filter(vis);
  // a dialog's title: aria-label, else the element aria-labelledby points to (in its own root; getElementById is not allowed on Lightning's shadow roots), else its first heading
  const clean = (t) => (t || "").replace(/\s+/g, " ").trim();
  const titleOf = (d) => {
    const label = clean(d.getAttribute("aria-label"));
    if (label) return label;
    const root = d.getRootNode();
    const named = (d.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean)
      .map((id) => clean(root.querySelector(`[id="${CSS.escape(id)}"]`)?.textContent)).filter(Boolean);
    if (named.length) return named.join(" ");
    // Lightning's modal has no name: its heading is slotted in from the host's light DOM, or inside the dialog
    for (const scope of [d, root.host].filter(Boolean)) {
      const heading = deepAll(scope, "h1,h2,h3,[role='heading']").map((h) => clean(h.textContent)).find(Boolean);
      if (heading) return heading;
    }
    return "";
  };
  return {
    testids: [...new Set([...document.querySelectorAll("[data-testid]")].map((e) => e.getAttribute("data-testid")))],
    dialog_open: dialogs.length > 0,
    dialogs: dialogs.map((d) => d.getAttribute("data-testid") || d.id || d.tagName.toLowerCase()),
    dialog_titles: dialogs.map(titleOf),
    forms: document.forms.length,
    lang: document.documentElement.getAttribute("lang"),
  };
}
"""

# Before a click or key press: would it submit a form, and how filled is that form?
SUBMIT_INFO_JS = r"""
(el, key) => {
  if (!el) return null;
  const form = el.form || el.closest("form");
  if (!form) return null;
  const tag = el.tagName, ty = (el.getAttribute("type") || "").toLowerCase();
  const submits = key
    ? (key === "Enter" && tag === "INPUT" && !["checkbox","radio","button","submit","reset"].includes(ty))
    : ((tag === "BUTTON" && (ty === "" || ty === "submit")) || (tag === "INPUT" && ["submit","image"].includes(ty)));
  if (!submits) return null;
  let filled = 0, empty = 0;
  for (const f of form.elements) {
    const t = (f.type || "").toLowerCase();
    if (["submit","button","reset","hidden","file","image","fieldset"].includes(t) || f.tagName === "FIELDSET") continue;
    if (f.tagName === "OUTPUT" || f.tagName === "SELECT") continue;  // a select always has a value
    const has = ["checkbox","radio"].includes(t) ? f.checked : (f.value || "").trim() !== "";
    if (has) filled++; else empty++;
  }
  return {
    form_index: [...document.forms].indexOf(form),
    form_testid: form.getAttribute("data-testid"),
    fields_filled: filled, fields_empty: empty,
    fill: filled === 0 ? "empty" : (empty === 0 ? "filled" : "partial"),
  };
}
"""

# Salesforce, in every document from its start: collect toast elements as they are added
# (a toast disappears after 3-5 s). TAKE_TOASTS_JS reads and empties the list.
ORG_INIT_JS = r"""
(() => {
  if (window.top !== window || window.__i18nToasts) return;
  const list = window.__i18nToasts = [];
  const SEL = ".forceToastMessage, .slds-notify_toast, .slds-notify--toast";
  const add = (el) => { if (!list.includes(el)) list.push(el); };
  const scan = (node) => {
    if (node.nodeType !== 1) return;
    if (node.matches(SEL)) add(node);
    node.querySelectorAll(SEL).forEach(add);
  };
  new MutationObserver((records) => { for (const r of records) r.addedNodes.forEach(scan); })
    .observe(document, {subtree: true, childList: true});
})();
"""

# Salesforce: the toasts collected since the last call, as {kind, title, message}. Reads the
# title and message elements, not the toast's whole text (that adds "Info notification.",
# "Press Control + F6 ..." and "Close"). Works on toasts already removed from the page.
TAKE_TOASTS_JS = r"""
() => {
  const list = window.__i18nToasts || [];
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  return list.splice(0).map((el) => {
    const text = (sel) => { const n = el.querySelector(sel); return n ? clean(n.textContent) : ""; };
    const kind = (String(el.className).match(/slds-theme(?:--|_)(\w+)/) || [])[1] || "";
    let title = text(".toastTitle"), message = text(".toastMessage");
    if (!title && !message) message = text(".slds-notify__content") || clean(el.textContent);
    return {kind, title, message};
  });
}
"""

# Salesforce: is Lightning still busy? A visible spinner; content in <main> (a visible
# control and some text, not only a heading); and a signature (element count and text
# length) that settle compares between polls. Walks into shadow roots: in Lightning's
# synthetic shadow DOM, document.querySelectorAll does not return a component's elements.
SETTLE_JS = r"""
() => {
  const all = (root, out) => {
    for (const el of root.querySelectorAll("*")) { out.push(el); if (el.shadowRoot) all(el.shadowRoot, out); }
    return out;
  };
  const shown = (el) => {
    if (!el.checkVisibility({visibilityProperty: true, opacityProperty: true})) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 || r.height > 0;
  };
  const SPIN = /(^|\s)(slds-spinner|slds-spinner_container|forceInlineSpinner)(\s|$)/;
  const CONTROL = "button, a[href], input, select, textarea, [role=button], [role=link], [role=tab], " +
    "[role=gridcell], [role=checkbox], [role=combobox], [role=textbox], [role=menuitem]";
  const els = all(document, []);
  const spinner = els.some((el) =>
    (el.localName === "lightning-spinner" || SPIN.test(typeof el.className === "string" ? el.className : "")) && shown(el));
  const main = els.find((el) => (el.localName === "main" || el.getAttribute("role") === "main") && shown(el));
  const text = clean((main || document.body || {}).innerText);
  function clean(s) { return (s || "").replace(/\s+/g, " ").trim(); }
  const content = !!main && text.length > 0 && all(main, []).some((el) => el.matches(CONTROL) && shown(el));
  return {spinner, content, sig: `${els.length}:${text.length}`};
}
"""

# A column header's position among the header cells of its row, for a table whose cells carry no
# aria-colindex: the cell at the same position of a body row is in that column.
CELL_POSITION_JS = r"""
(header) => {
  const row = header.closest("[role=row], tr");
  if (!row) return 0;
  const cells = [...row.querySelectorAll("[role=gridcell], [role=cell], [role=rowheader], [role=columnheader], td, th")];
  return Math.max(0, cells.indexOf(header));
}
"""

# The selected rows of every grid (aria-selected="true"), one per record (see ROW_HELPERS_JS).
# Language independent: it reads no labels of controls.
SELECTED_ROWS_JS = r"""
() => {
__ROW_HELPERS__
  const all = (root, out) => {
    for (const el of root.querySelectorAll("*")) { out.push(el); if (el.shadowRoot) all(el.shadowRoot, out); }
    return out;
  };
  const records = new Map();
  for (const row of all(document, [])) {
    if (row.getAttribute("role") !== "row" || row.getAttribute("aria-selected") !== "true") continue;
    const grid = rowGrid(row);
    if (!records.has(grid)) records.set(grid, new Map());
    const rows = records.get(grid);
    const key = rowKey(row) ?? row;
    rows.set(key, rows.get(key) || rowLabel(row));
  }
  const labels = [];
  for (const rows of records.values()) for (const label of rows.values()) labels.push(label || "(a row without text)");
  return labels;
}
""".replace("__ROW_HELPERS__", ROW_HELPERS_JS.strip("\n"))

# fill on a grid cell: where the focused editor is after Enter. "in_cell": still in this cell;
# "same_column": in another cell of the same grid and column (Bryntum opens the next row's editor);
# null: no editor has focus, or one somewhere else.
CELL_EDITOR_FOCUS_JS = r"""
(cell) => {
  let a = document.activeElement;
  while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  if (!a || !a.matches("input, textarea, [contenteditable=''], [contenteditable='true']")) return null;
  for (let n = a; n; n = n.parentNode || n.host) if (n === cell) return "in_cell";
  const other = a.closest("[role=gridcell], [role=cell], td");
  const grid = (el) => el.closest("[role=grid], [role=treegrid], table");
  const column = (el) => el.getAttribute("aria-colindex") || el.getAttribute("data-column");
  if (!other || grid(other) !== grid(cell) || column(other) === null || column(other) !== column(cell)) return null;
  return "same_column";
}
"""

# fill on a grid cell: the texts of the cell's row, cell by cell (the empty ones left out).
ROW_TEXTS_JS = r"""
(cell) => {
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const row = cell.closest("[role=row], tr");
  if (!row) return [];
  return [...row.querySelectorAll("[role=gridcell], [role=cell], [role=rowheader], td, th")]
    .map((c) => clean(c.innerText)).filter(Boolean);
}
"""
