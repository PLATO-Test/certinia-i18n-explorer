---
worth: yes
added: 2026-11-30
---
# no end-to-end test of a run through the browser

The upstream `tests/test_browser_integration.py` was removed on 2026-11-30: it needed i18n-explorer's demo
site on `http://localhost:5001`, which the fork does not have, so it was always skipped. It was the only
test of the whole path through the server, and nothing replaces it yet:

- `start_run` → `page_info`, `read_page`, `navigate` refused off the origin, `screenshot`, a missing
  `click` target, `report_finding` (invalid and valid) → `finish` → `read_page` after the run;
- the run folder: `report.md`, `findings.json`, `trajectory.jsonl`, `screenshots/` with relative paths,
  no absolute project path in the trajectory;
- the budget winding down: WRAP UP at 90 %, EXHAUSTED at 100 %, `status budget_exhausted`.

Add it back when `start_run` and `browser.py` are adapted to Salesforce (sf auth, the org's origin set),
against a page the test serves itself (`http.server` on 127.0.0.1, a free port), so it always runs and
needs no login or sandbox write. The old file is in git history (`git show 1350c28:tests/test_browser_integration.py`).
