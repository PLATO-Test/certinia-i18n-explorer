# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.18.4] - 2026-12-11

### Changed

- **The comment `/i18n-setup` writes at the top of `config/run.yaml`** no longer points to `examples/run.yaml`: a
  person who installed from the marketplace does not have that file at hand. It now reads
  "Written by /i18n-setup; run it again to change these values."

## [0.18.3] - 2026-12-11

### Fixed

- **The first start no longer times out.** On a new machine Claude Code gave up on the plugin's server after 30 s
  (`/mcp`: failed, reconnect needed), because `uv run` had to download Python and the packages first. `.mcp.json`
  now starts a launcher (`server/certinia_i18n_explorer/launcher.py`, standard library only) that needs only
  Python: it answers Claude Code's `server/discover` and `tools/list` at once, from the server's own answers
  captured in `launcher.json` (`python -m certinia_i18n_explorer.launcher_data`; a test captures again and
  compares), and starts the real server as before. Once the server answers, every message passes through as it
  is. A tool call before that waits up to a minute, then says the plugin is still preparing; it is never run
  later. On a machine without Python the plugin connects after about 6 s (the Python download) instead of failing.
- The `SessionStart` hook asks uv for Python 3.14, as the launcher and the server do. Before, a machine without
  Python downloaded two (the newest one for the hook), and the hook started about 20 s later.
- `docs/getting-started.md`: step 4 (connected within seconds; the first message waits for the preparation),
  troubleshooting rows for a failed first start on a slow connection (`MCP_TIMEOUT`) and for "still preparing".

## [0.18.2] - 2026-12-11

### Added

- **Production orgs are refused.** `config/run.yaml` (so `/i18n-setup`, `doctor` and every run) takes only a sandbox
  URL, `https://<name>.sandbox.my.salesforce.com`; `setup config` refuses a production My Domain or Lightning URL.
  And the org itself must say it is a sandbox: the userinfo answer the plugin already gets before its first change
  (the user check before the language switch and the cleanup, and before every login link) must name a
  `*.sandbox.my.salesforce.com` domain (`urls.custom_domain`). No extra request and no new permission
  (`SELECT IsSandbox FROM Organization` needs View Setup and Configuration, which the test users do not have).
  `doctor` shows `sandbox` in each role row.
- `docs/salesforce-admins.md`: a one-page checklist for the Salesforce admins who issue the sandbox users (a staff
  and a manager user per person, their access, the data, and what a run changes in the sandbox).

### Changed

- `docs/getting-started.md` rewritten along the install path: before you start (including a first login per user
  and "a sandbox only"), install, `/i18n-setup`, first run, use cases, the report, logins and security, update,
  uninstall, and one troubleshooting table from what the person sees (`doctor` first). Each step: what to do, what
  you should see, what to do if not, with the real output of the commands. It now holds the run options, the
  presets, what a run changes in the sandbox (the cleanup and the language switch only with `--lang`) and the run
  folder's files.
- `README.md` is a short overview that points to the docs.

## [0.18.1] - 2026-12-11

### Changed

- Install from the GitHub marketplace, tried as a new person would (an empty Claude Code configuration): the docs
  now add it by its HTTPS URL and install the plugin for the user (user scope, every folder) instead of
  `--scope local`. The repository is public: no GitHub account or sign-in is needed.
- Update: close every session, `claude plugin marketplace update`, `claude plugin update` (tried from 0.18.0 to this
  version); the docs say what each prints. A commit without a new version is not picked up.
- `docs/releasing.md`: how a release is cut (version in `pyproject.toml`, `plugin.json` and `uv.lock`, a
  `CHANGELOG.md` entry, a tag on `main`). A test checks the version in `uv.lock`: a stale lock stops the server.

## [0.18.0] - 2026-12-11

### Added

- **`/i18n-setup`**: a skill that sets the plugin up in a working folder and checks it, in Claude Code (terminal or
  desktop app), with no commands to type. Behind it, `python -m certinia_i18n_explorer.setup`:
  `doctor` (a read-only table: plugin and data folder, working folder not under OneDrive, uv, Python environment,
  Chromium, `config/run.yaml`, the sf CLI, per role: logged in, token alive, right user, active, language, own User
  editable, login link, the staff user's Manager is the manager user; use cases, settings, Claude Code's
  "needs login" cache; each row with its fix), `config` (writes `config/run.yaml` from the URL and the two users,
  turns a Lightning URL into the My Domain URL, and copies `examples/usecase.md` to `usecases/UC-01.md` into an empty
  `usecases/`), `install`, `settings` (the tool permission and `MCP_TIMEOUT` in `.claude/settings.local.json`),
  `login --role` (reuses a login the machine already has under another alias, else `org login web` with a 5-minute
  window; reports a wrong user after the login), `language --role`, `clear-auth-cache` and `logout`.
- `examples/usecase.md`: the UC-01 example of the getting-started guide.
- A test fails on `--project certinia-i18n-explorer` (the old clone path) in the package, the texts and the docs.

### Changed

- **`sf_auth check [--fix]` is gone: use `/i18n-setup doctor` and `/i18n-setup`.** `sf_auth.py` keeps the library
  (`load_config`, `check_role`, `restore_language`, the language note). `load_config` checks the shapes of the file
  (a scalar or a list document, `roles` of the wrong type) and raises `ConfigError`.
- Every fix text says "run /i18n-setup" (run errors, the sf CLI's not-installed message, the report's language
  note); `mask_tokens` also masks login links (`frontdoor.jsp`, `otp=`, `sid=`).
- `logout` removes the logins from this laptop only; it does not revoke them at Salesforce (`sf org logout` does
  not). The README says how to revoke them there.
- Getting started: create an empty working folder, install the plugin, start Claude Code, type `/i18n-setup`.

## [0.17.1] - 2026-12-11

### Changed

- Docs: each person creates their own working folder; nobody hands one out. Getting started step 2 makes the
  folder and gives the text of `config/run.yaml` (the sandbox URL, the staff and manager users) and of a first
  use case. Nothing is cloned or copied: the plugin is installed from the GitHub marketplace
  (`claude plugin marketplace add PLATO-Test/certinia-i18n-explorer`) and the setup commands run from the folder
  Claude Code downloads it to (`$plugin`). The README says the same.

## [0.17.0] - 2026-12-10

### Changed

- **The sf CLI and its login live in the plugin's data folder; no `pwsh`, no `.tools/sf.ps1`, no Node.js.** New
  `sf_cli.py`: `python -m certinia_i18n_explorer.sf_cli install` downloads Salesforce's standalone sf CLI
  (2.161.16, sha256 checked, 40 MB, about 2 minutes to unpack) into `${CLAUDE_PLUGIN_DATA}/sf/<version>/`, and runs it as
  its own `node.exe run.js` with `HOME` and `USERPROFILE` set to `<data>/sf-home` (the logins) and
  `SF_DATA_DIR`/`SF_CACHE_DIR` there too. The install is locked, writes through long `\\?\` paths, skips links and
  checks `--version` before it publishes the folder; older version folders are kept.
- `sf_auth`: `--data-dir`; the data folder is `--data-dir`, else `CLAUDE_PLUGIN_DATA`, else the one folder found under
  `~/.claude/plugins/data`. The `alias` of a role is optional (`<org>-<role>`, `<org>` the My Domain name). A
  `sf_command` in `run.yaml` is still run as written, so `[pwsh, -NoProfile, -File, .tools/sf.ps1]` keeps working.
  Fix texts name the command with the data folder in use; `login_cmd` and `default_sf` are gone.
- A missing CLI: `start_run` answers `run_not_started` with the install command; `sf_auth check` exits 2.
- Token-shaped text (`00D...!...`, `5Aep...`) in an sf CLI error is masked before it reaches a check result or
  `AuthError`. A file error during `sf_cli install` (access denied, disk full) prints a message, not a traceback.

### Added

- **The language check.** `sf_auth check` shows each role's language and locale (`, en_US:en_CA`; "not English"
  when it is not). Before a run first switches a role's language it notes the original pair in
  `<data folder>/language-pending/<username>.json`; the note goes once the restore is read back. A note that stays
  (the restore failed, or the run was killed) makes `check` report `language` with the usual and the current pair,
  `check --fix` writes the usual pair back (`sf data update record` on the role's own User, then a read-back), and a
  new `--lang` run refuses to start until then, also from another session (before, only the same server knew).

### Moving an existing login

Close every Claude Code session, then run `sf_cli install`. Copy `<working folder>\.tools\sf-home\.sfdx` to
`<data folder>\sf-home\.sfdx` only if that does not exist yet (each login is encrypted with the `key.json` beside it,
so two stores cannot be merged; otherwise log in again with `check --fix`). Keep the aliases in `run.yaml`, then run
`sf_auth check`.

## [0.16.1] - 2026-12-10

### Changed

- **The report's calls table adds up to "Budget used".** It now has a row for every call the budget counts:
  `next_pass`, `report_finding` and `finish` too, after the application tools, in the server's tool order.
  Before, it left them out, so its total (41) did not match the run's 56 calls.

## [0.16.0] - 2026-12-10

### Changed

- **The report's header and Coverage section fit a Salesforce run.** The old ones came from the public-site tool:
  `1 pages · 1 dialogs opened · 0 form submissions` and a Page / Dialogs / Forms table with the one Lightning URL
  and a dialog called `section`. Now:
  - the title is the use case and the target language (`# UC-01 · French (fr:fr_CA)`); the "Target" and "Site" rows
    are one "Org" row with the org's host;
  - Coverage has, per pass: the checkpoints (one table, a pass without a checkpoint is marked `only in pass N`),
    the dialogs by title, the toasts (what Save, Submit and Delete answered) and the counts of calls.
  The blocked navigations line stays. `coverage.py` is rewritten for this (pages, languages and forms are gone).
- **The trajectory records each open dialog's title** (`dialog_titles`, next to `dialogs`): the dialog's
  `aria-label`, or the element its `aria-labelledby` names, or its first heading. Why: `dialogs` holds the testid
  or the tag, which for a Lightning modal is `section`.
- `findings.json` is unchanged (no schema bump): the section is built from the trajectory only.

## [0.15.0] - 2026-12-10

### Changed

- **Findings no longer carry page URLs** (findings schema 4.0.0, major): `target_url` and `en_url` are removed.
  Timesheet Entry is a single-page app, so every finding of a run had the same Lightning URL
  (`/lightning/page/home`) and it told the reader nothing. A finding is located by its pass, checkpoint, evidence
  (the checkpoint's screenshot or the pass's latest screenshot, and the trajectory step) and element. The report
  drops the "<LANG> URL" and "EN URL" lines. `run.base_url` stays: it is the org once, in the report header.
  `trajectory.jsonl` still records the URL of every step.
- **Evidence no longer matches on a page path**: without a checkpoint it is the pass's latest screenshot and the
  reporting call's own trajectory step.
- **Agent prompt** (`explorer*.md`, all four): only the `target_url, en_url` bullet of the Reporting section is
  removed, because `report_finding` no longer accepts these fields. Nothing else changed.

## [0.14.1] - 2026-12-10

### Changed

- **`fill` with `values` is described more plainly** (`texts/tools.yaml`): `values` is its own argument next to
  `target`, not inside it, and its keys are the column headers exactly as `read_page` shows them in the pass, which
  follow the page language ("Mon 7", "lun. 7"). Why: in the 0.14.0 live runs 3 of 4 passes needed a second `fill`,
  once for `values` put inside `target`, once for a guessed French header ("Lun 7").
- **A `values` object put inside `target` is taken as the argument** instead of failing with "got neither".
- **A column that is not found lists the grid's column headers** in the error, so the agent can retry with the
  exact text.

## [0.14.0] - 2026-12-10

### Changed

- **The login link comes from the REST token, not from three sf CLI calls.** `SfRest.frontdoor` asks
  `/services/oauth2/singleaccess` for a one-time frontdoor URL: the same endpoint `sf org open --url-only` uses, in
  0.12-0.15 s instead of 13-17 s (three pwsh + Node processes). The user is checked at every opening with one
  `userinfo` call (the right username, `active`). singleaccess answers 403 on an expired token: it is renewed and
  asked once more (only there; a write is never retried). The answer must be an `https` URL of the org's own host
  on `/secur/frontdoor.jsp`, else a fixed error that shows neither the URL nor the body.
- **One connector per run** (`server.salesforce` returns a `SalesforceRun`): the opener, the cleanup and the language
  switch share the tokens, and `Session._redact` takes every token from the connector, so a run without `--lang`
  redacts its API token too.
- **The tokens of the run's roles are fetched in parallel** with each other and with the Chromium start
  (`Connector.prefetch`; with `--lang` the manager's too). A failed prefetch is silent; the first use fetches again
  and raises the real error.
- A checkbox or radio is clicked with a 1 s first try before the label fallback (it waited 5 s on every SLDS checkbox).
- **Agent-facing** (the agent prompt is unchanged; the agent learns it from the tool descriptions and schema):
  `fill` takes `values` (column -> value) with a target `{row}` to enter several cells of one grid row in one call,
  stopping at the first cell that does not take its value; `checkpoint` returns the page text, as `read_page` does,
  then (pass 2) the English reference; the `click` description says what `index` counts (controls marked
  `aria-hidden`, usually everything behind a modal, are not counted).
- The `start_run` and `next_pass` events of `trajectory.jsonl` have `timing` (browser start, tokens, cleanup,
  each opening's `frontdoor_s` and `load_s`, the language check); a row `fill` records `cells` and `stopped_at`.

### Removed

- `sf_auth.frontdoor_url`. The preflight `check [--fix]`, `check_role` and `ensure_login` stay.

## [0.13.0] - 2026-12-09

### Changed

- **The cleanup and the language switch call the Salesforce REST API directly.** Each of their operations used to
  start the sf CLI (pwsh + Node, 3.5 s warm and 12 s cold); in the UC-01 run `20261209-132200-*` that made
  `next_pass` 73 s, `finish` 13 s and the start about 150 s. A REST call from Python takes 0.2-0.3 s. The new
  `sf_rest.py` (standard library only) takes each role's access token from `sf org auth show-access-token` (which
  also refreshes a stale one; `org display` hides the token), once per role per run, and keeps it in memory only.
  A 401 fetches a new token once and retries once; a second one stops with the `check --fix` message. A GET is
  retried on a network error; a write never is (a timed-out Reject or delete may have been applied, and the
  cleanup's re-reads decide). The sf CLI still gives the login link (`frontdoor_url`) and runs `sf_auth check`.
- `LanguageSwitcher(role, client)` and `Passes(role, connect, target, ...)` take REST clients, not a runner and the
  instance URL. The manager's Reject is a POST to `/process/approvals/` with the manager's token (no temp file).
- Every API token of the run (staff and manager, initial and refreshed) is redacted in every output
  (`Session._redact`), as the frontdoor URL already was.
- The `start_run` event of `trajectory.jsonl` has `elapsed_s`, like every other tool.
- Hardening after review: a redirect is never followed (urllib would forward the Authorization header), so a 3xx is
  an error; a query page that is not a whole result (no `records` list, no boolean `done`, or `done: false` without a
  usable `nextRecordsUrl`) is an error, so a partial or empty scan cannot start or pass the cleanup; a body that
  cannot be read is a network error (a GET is retried, a write is not); every token of the run is scrubbed from
  error messages where they are built, and `start_run`'s setup error is redacted.

### Tests

- The fake Salesforce (`tests/sfdoubles.py`) has two entrances, the sf CLI's token fetch and the REST transport.
  The token decides the role; a request the role may not make, an unknown one or one with a dead token is
  refused (through `_refuse`, never a bare assert), and an autouse fixture fails the test even where the code
  caught the error.
- New `test_sf_rest.py` (requests, 401 refresh, retries, error messages, no token in any message, the real
  transport against a local server); token expiry, a refresh that fails, the tokens per role and the redaction of
  refreshed tokens in `test_passes.py`.

## [0.12.0] - 2026-12-09

The test suite after review 20 (brief 21), and the fixes it led to.

### Fixed

- **Tokens in findings.json, report.md and checkpoints/*.txt.** Redaction ran on tool results and on the trajectory
  only. Login URLs and known secrets are now redacted in every output file; a test sweeps every file of a whole
  two-pass run for the sf access token, the Reject's headers, the Aura token and the frontdoor token.
- A native `prompt()` is answered with its default text (Playwright's `accept()` sent an empty string).

### Changed

- **Native dialogs reach the agent.** An `alert`, `confirm`, `prompt` or `beforeunload` an action raises is still
  accepted, and the action's result now names it: `native confirm: "…" (accepted)`. A `beforeunload` ("leave this
  page?") is marked as Chrome's own text, not the application's, so it is not reported as a translation problem.
  Each one stays recorded in `trajectory.jsonl` (`native_dialogs`).
- **The base-URL mode for a public site is removed.** A run needs `--usecase` or `--role`; a URL argument is
  refused. Gone: the origin lock with its www twin, `open_base`, the public-site settle, their texts and tests.
- **Findings schema 3.1.1 (patch, descriptions only).** `typed_origin` is the org's My Domain and
  `effective_origin` its Lightning app. The report's Site row reads "(opened from <My Domain>)".

### Tests

- New: the budget's wind-down through `Session.call` (wrap-up, refusal after a limit, the findings' grace, calls
  after finish, time and screenshot limits, a tool that raises); `select`, `page_info`, a truncated `read_page` and a
  clipped full-page screenshot in a run; a Reject the API accepts that does not take
  effect; native dialogs; a static check that every `msg()` key exists and formats with its arguments, every
  message is used, and the prompt and tool texts name only real tools, fields, categories and options.
  Session tests check every step's result (`call_ok`): a step that failed or was refused no longer passes unseen.
- `tests/conftest.py`, `helpers.py` and `sfdoubles.py` replace five copies of the local server and the imports
  between test modules. The report tests run on a Salesforce-run fixture; the two scenario tests are split into
  named tests over one shared run.
- A `browser` marker: `uv run pytest -m "not browser"` runs without Chromium in seconds. The DOM tests launch
  the server's Chromium build and fail, not skip, without it. The adjust tests no longer wait out 30 s caps.

## [0.11.0] - 2026-12-09

### Added

- **Findings schema 3.1.0 (minor).** The browser locale of each pass is recorded: `browser_locale` in the
  `start_run` and `next_pass` events of `trajectory.jsonl` (`start_run` also in a run without passes), in
  `run.passes[]` of `findings.json`, and in the pass row of `report.md` ("browser locale `fr-CA`").
  Why: brief 18's live runs could not confirm that the locale follows the pass; "fr-CA" appeared nowhere.
  The Accept-Language header carries the same value (checked in Chromium, `test_lightning_dom.py`).

## [0.10.0] - 2026-12-09

### Changed

- **Findings schema 3.0.0 (breaking): neutral names for the target language.** `fr_url` → `target_url`,
  `fr_text` → `target_text`, and the `locale` value `fr` → `target` (`en` is unchanged). New optional
  `run.target` (`language`, `locale`, `name`), recorded once per run with two passes, says what "target" is.
  Why: a German run (brief 16) had its German text in `fr_text` and a report that said "Canadian French", "FR URL"
  and "Other or undeclared language" for every German page.
- `report.md` takes the language from the run: "reads both English and German", "Appears in: German version",
  `DE URL` / `DE text`, and a coverage group for the target language's pages (by `<html lang>`), not only for `fr`.
  A run without `run.target` says "the target language" and `TARGET`.
- `languages.yaml`: every language has a `name` (English), used in the report.
- The agent prompt (`explorer.md` and the three presets): only the field names (`target_url`, `target_text`) and the
  `locale` value (`target`) change, because the schema they report against changed.

- The browser's language follows the pass instead of a fixed `fr-CA`: `en-US` in pass 1 and in a run without
  passes, then the target locale of `--lang` (`de_DE` gives `de-DE`, `zh_CN` gives `zh-CN`) for pass 2. This is the
  context's `locale` (`navigator.language` and `Accept-Language`); a context's locale cannot change, so `next_pass`
  opens a new context (`BrowserSession.set_locale`) before it logs in again. The page's language still comes
  from the Salesforce user. Test: `tests/test_lightning_dom.py::test_the_browser_locale_follows_the_pass`.

## [0.9.1] - 2026-12-08

### Changed

- Docs only. `README.md`, `docs/getting-started.md` and `docs/how-it-works.md` are rewritten for Certinia PSA
  in a Salesforce sandbox: the working folder, the two roles, the one-time login (`sf_auth check --fix`),
  `/i18n-explore --usecase UC-01 --lang fr:fr_CA`, the two passes, the cleanup of the week, the language
  restore, the org lock, writing a use case, the outputs and what a run changes in the sandbox. The
  upstream public-site material (base URL, side-by-side EN/FR, measured preset table) is gone; one line says
  the base-URL mode still exists.
- `docs/findings-schema.md`: `schema_version` is `2.2.0`; the `fr_*`/`en_*` fields and `element` are described for
  a Salesforce run (target-language pass, no `data-testid`).
- `CLAUDE.md`: the "docs still describe upstream" note is removed.

### Removed

- `examples/sample-report/`: upstream's output for a public demo site. A real UC-01 report is a backlog item
  (`docs/backlog/real-sample-report.md`).

## [0.9.0] - 2026-12-08

### Changed

- The agent prompt (`explorer.md` and the three presets): Submit is allowed when the use case says so; otherwise the
  agent opens the Submit dialog, reads it and presses Cancel, as before. Recall, Approve, Reject, Delete (the row
  rule) and other weeks stay forbidden. Why: since 0.8.0 the cleanup removes a Submitted timecard before each pass,
  so the old blanket "never Submit" is no longer needed, and the team's UC-01 ends with a real Submit.
- `usecases/UC-01.md` (working folder) ends with Submit instead of "Do not submit".

### Fixed

- `next_pass`'s description still said it deletes only Saved timecards and is refused when the week holds other
  statuses; since 0.8.0 it cleans the week whatever the status. The text now says so.

## [0.8.0] - 2026-12-08

### Changed

- The cleanup before each pass brings the run role's current week to "nothing visible" in every status, not only
  Saved: Saved and Rejected timecards are deleted by Id; a Submitted one is rejected through the approvals REST API
  by the run user's `Manager` (a role of `config/run.yaml`), re-read (Rejected), then deleted; an Approved one is
  adjusted to Canceled in Timesheet Entry (the row menu `Adjust Timecard`, never Save; the server's browser, as
  the run role, in English); a Canceled one is left and listed (it is locked for good and hidden in the page).
  Any other status stops the pass. Every check (the scan, the approver, the workitems, an `adjust` that exists)
  comes before the first write, and a final scan allows only Canceled timecards. Pass 1 switches to the English
  baseline before the Adjust, pass 2 adjusts before the switch to the target language. The scope is unchanged:
  the run role's own resource Contact, the week containing `TODAY`, writes only by Ids from the scan.
- `BrowserSession.adjust_approved`: one row at a time, waits for the Aura response of `adjustTimecard`, and a route
  guard aborts any POST that names `adjustTimecard` and holds a timecard Id (prefix `aHW`) the scan did not find; the
  Ids are searched in the whole body, because the live page sends more than one POST that names the method. Every POST that names it is kept (token and context left out) in
  `adjust_requests`, written to the trajectory (`start_run` / `next_pass` event) and appended to a refusal, so a refusal
  can be judged on the real body. The first live bodies are `tests/fixtures/adjust_requests.json`: besides the action, the page
  posts a telemetry call (`logCustomInteraction`) whose `interactionKey` names `adjustTimecard` and holds no timecard Id. The routine waits for the response to the POST that holds a scanned Id. It
  waits up to 30 s for the Approved rows (the grid fills in after the page settles). At the end it reloads the org and
  checks that no `Unsaved` row is left.
- The cleanup record (`cleanup` event, `findings.json` `run.passes[]`, the report, the `start_run` and
  `next_pass` results) lists what was deleted, rejected, adjusted and left Canceled. Findings schema 2.2.0
  (new optional `rejected_timecards`, `adjusted_timecards`, `canceled_timecards`; `deleted_timecards` now holds every
  deleted timecard).
- Agent prompts: "deletes Saved timecards before each pass" became "cleans the week before each pass". The
  server's cleanup now does more than delete, and the old wording would have told the agent that only Saved
  timecards are touched. The prompt is otherwise unchanged.

## [0.7.0] - 2026-12-08

### Changed

- `fill` on a grid cell (`row` + `column`) enters the value in one call: it clicks the cell, opens its editor
  with Enter, types, commits with Enter, closes the editor Bryntum then opens in the next row of the same column
  (Escape), and returns the cell's new value and the texts of its row. If the editor it opened stays open after
  Enter (the value was refused), it cancels the edit and says so; if the field did not take the value as typed
  (Bryntum's number field ignores letters), the result says what it held; a cell that opens no editor is an error. In
  run 20261208-105117 a cell took 5 calls (click, Enter, press "8", Enter, Escape), 50 per run. The `press`
  text no longer teaches the step-by-step flow.
- The result of a click lists the selected grid rows when the click changed them, and always after a click on a
  checkbox: `selected rows now (1): "Design and Execution"`. Language independent (`aria-selected`), one entry
  per record.
- `read_page` marks Bryntum's second row element of a record (the right subgrid, same `data-id` and
  `aria-rowindex`): `row selected (continues row "Design and Execution")`, so a selected record no longer reads
  as two selected rows.
- `report_finding`: a finding about the English version (`locale: en`) names a checkpoint of pass 1, the
  English pass, also when it is reported in pass 2 (it was refused, run 20261208-105117). A finding about the
  target language still names a checkpoint of its own pass. Its evidence comes from that pass: the checkpoint's
  own screenshot and trajectory entry. The report says "checkpoint `submit-dialog` (pass 1)".
- A Salesforce run refuses Certinia's old Time Entry page (`/lightning/n/pse__Time_Entry`, a navigation item of
  the app), like Setup: `navigate` to it is refused, and a click that leads there (a link, or Lightning's in-page
  routing) is reported and the browser goes back. The message says that the timesheet is the Time Entry tab on the
  home page. Cause, run 20261208-114450 (stopped in pass 1): right after `start_run` and `page_info`, without a
  `read_page`, the agent called `navigate("/lightning/n/pse__Time_Entry")`, a URL it knew of Certinia (the
  standard PSA tab), because UC-01 said only "Open Time Entry". That page is not used in this org; nothing was
  saved there (SOQL). Three causes, three changes: this refusal; `navigate`'s text and the agent prompt (all four
  agents) now say to start with `read_page` on the current page, move by clicking what it shows and use
  `navigate` only for a URL seen in a result, never a guessed one; UC-01 and UC-07 (working folder) say "Open
  the Time Entry tab" (a run always starts on the home page, so the use case does not say it).
- `read_page` (and a checkpoint's text) is capped at 16,000 characters (was 12,000): in run
  20261208-115134 the Notes dialog over a filled grid was 13,433 characters in French.
- Findings schema 2.1.0: new optional finding field `checkpoint_pass`, set by the server (see
  `docs/findings-schema.md`).
- The agent prompt (all four agents), besides the start above, two lines, because the tools changed: before Delete the agent checks the
  selection in the click result (it used to check in `read_page`, and in the run it did so only after the
  dialog had opened); an English problem noticed in pass 2 names its pass 1 checkpoint.

## [0.6.1] - 2026-12-08

### Fixed

- The report's pass rows count in the singular and the plural: "1 Saved timecard deleted before it",
  "1 checkpoint" (they said "1 Saved timecards").

## [0.6.0] - 2026-12-08

### Changed

- **Breaking:** the roles are renamed: `resource` is now `staff`, `approver` is now `manager`. The role keys of
  the run config (`config/run.yaml`, `examples/run.yaml`), `start_run --role` and the `role` of a use case
  (`usecases/*.md`) take the new names. Rename the keys under `roles:` in your run config: with the old keys,
  `--usecase UC-01` (role `staff`) is refused as not in the run config. The sf CLI aliases (`certinia-staff`, `certinia-manager`) do not change. Certinia's own words
  (a timecard's resource, `pse__Resource__c`, the approver of a timecard) are not role names and stay.

## [0.5.0] - 2026-12-08

### Changed

- Charters are now use cases (the team's name, decisions D13 and D14). One Markdown file per use case,
  `usecases/<ID>.md` in the working folder: a front matter with only `role`, a heading `# <ID> <title>`, then
  free text that says what to do. `role` takes one role or a list; a list of more than one role is refused
  for now (it needs `act_as`). The id is the file name. Files written on Windows (BOM, CRLF) read the same.
  `start_run --usecase ID` reads it and takes the role from it (a different `--role`, or a base URL, is an
  error); the agent gets the text in the results of `start_run` and `next_pass` (template `usecase` in
  `texts/tools.yaml`). Check all use cases with
  `uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.usecases check`.
  `--charter`, `charters/*.yaml` and `charters.py` are gone.
- `--start` is gone: a Salesforce run always starts on the home page. A run with `--role` and no use case is
  otherwise unchanged.
- `findings.json`: `run.charter` is renamed `run.usecase`; `report.md` has a "Use case" row. Findings schema
  2.0.0 (a renamed field; see `docs/findings-schema.md`).
- `agents/*.md` (all four, the same body): the use case decides what the agent does; without one it explores
  as before. The submit dialog is no longer a default checkpoint (a use case asks for it, as UC-07 does). The
  rules on changes stay and hold over a use case: never Submit, never Recall, Approve or Reject, never delete a
  saved record, never another week. Deleting is allowed only for a row the agent added in the pass, before its
  timecard was ever saved (after a Save, nothing), selected with the row's own selection cell (never the
  select-all header), after checking in `read_page` that this row and only it is selected; if unsure, nothing.
  UC-01 removes the empty task row this way. Why: the run now follows the team's use cases instead of the agent's
  own plan, and the old rule "never Delete anything" forbade a step of UC-01; the selection check follows a review
  by Codex (deleting the wrong row was possible because `read_page` did not show the selection). The cleanup
  sentence now says it happens only in a run with two passes. The `pass_1_started` text no longer asks for the
  submit dialog.
- `read_page` drops a role="presentation" (or "none") wrapper that has no name, text, state or tabindex and shows
  its content in its place. On the Timesheet Entry page with three rows: 12,205 -> 9,459 characters, so the
  12,000 cap holds (it cut that page before). A presentation with text ("Mon 7"), empty grid cells and rows stay.

### Added

- A grid cell as a target of `click`, `press`, `fill` and `inspect`: `row` (text in the row, for example the
  task name) plus `column` (the visible text of the column header, for example "Mon 7"; else its accessible
  name, exact or a part). The cell is the row's element with the header's `aria-colindex`, else the cell at the
  header's position (a plain table). Several matching rows need `index`. Why: an hour cell of the Timesheet
  Entry grid (Bryntum) has no accessible name until it has focus, and `read_page` shows every hour cell as
  `gridcell "0.00"`, so role + name could only reach it by a count of all cells. The editor that Enter opens is
  `textbox "Mon 7"`, which `fill` already reaches.
- `read_page` shows `selected` for `aria-selected="true"` (Bryntum marks a selected grid row only this way) and
  `checked` / `unchecked` / `mixed` for `aria-checked` on an element that is not an `<input>`.

### Fixed

- A Windows path in `--output-dir` (`C:\Users\me\runs`) lost its backslashes: the arguments were split with
  `shlex.split`, where a backslash escapes. Quotes still group words; a backslash is now an ordinary character.

### Verified

- `uv run pytest` (362 passed): use case reading and validation, options, outputs; `tests/test_grid_cell.py`
  runs a local imitation of the grid (shadow root, `aria-colindex`, unnamed cells, an editor that Enter opens
  and commits, read-only sums, a footer row) through `Explorer.call` and enters 8 hours Monday to Friday with
  click (row + column), press Enter, fill, press Enter. `claude plugin validate .` (the one warning, CLAUDE.md
  at the plugin root, is as before). `usecases check` on the working folder: UC-01 and UC-07 ok.
- Live, read only (driving the server's `Explorer`, role `resource` through `--usecase UC-01`, no `--lang`):
  `start_run` returned the use case text; Time Entry → Create from Assignments → AI Test Tool Pilot → Create;
  `click {row: "Analysis", column: "Mon 7"}`, `press Enter` opened `textbox "Mon 7"`, `fill` 8, `press Escape`;
  `inspect` of that cell read 0.00 again. In a second session, `click {row: "Design and Execution", column:
  "Toggle selection of entire dataset"}` (the selection column, matched by its accessible name) turned the
  toolbar's `Delete` from disabled to enabled (Delete was not pressed). After the `selected` change, the same
  step showed that row (in both subgrids) and only it as `row expanded=true selected`, and the page's `read_page`
  was 9,459 characters, not cut. Not saved; a SOQL query afterwards found no timecard of staff in the week.

## [0.4.0] - 2026-12-07

### Added

- Charters: one scenario per file, `charters/<ID>.yaml` in the working folder, with the fields `id`, `title`,
  `role`, `start`, `goal`, `focus`, `out_of_scope` (`goal`, `focus` and `out_of_scope` are a text or a list of
  items). `start_run --charter ID` reads it and takes `role` and `start` from it; an explicit `--role` or
  `--start` that differs from the charter, or a base URL, is an error. The agent gets the charter's text in the
  results of `start_run` and `next_pass` (template `charter` in `texts/tools.yaml`). A charter is validated
  when it is read; every error names the file and the field (a list item that YAML reads as a mapping, because
  it contains `: `, says so). Check all charters with
  `uv run --project certinia-i18n-explorer python -m certinia_i18n_explorer.charters check`. A run without
  `--charter` is unchanged.
- `findings.json`: `run.charter` (`id`, `title`); `report.md` has a Charter row. Findings schema 1.6.0
  (optional field only; see `docs/findings-schema.md`).

### Fixed

Found by the first run through the plugin (Claude Code, `claude -p`, `--plugin-dir`), whose agent could not see
the Lightning web components:

- `read_page` stopped at a shadow host, so a whole LWC component (the Timesheet Entry grid, the
  "Create from Global Projects" dialog) came out as one line of text with no roles to address. It now walks
  open shadow roots and slots, finds `aria-labelledby` / `aria-describedby` ids in the element's own tree and
  its hosts' trees (Lightning's synthetic shadow root refuses `getElementById`), treats a
  `display: contents` host as visible, and marks text as visually hidden only for the clipped assistive-text
  pattern, not for an inline component host without a box.
- "dialog open" in action results (and `dialogs` in the trajectory) missed a Lightning modal inside a shadow
  root; it now searches open shadow roots.
- A checkbox or radio drawn by SLDS (the real input is a 1-px clipped element under a styled label) timed out on
  `click`; after the timeout the server clicks its label in the page.
- A target's role + name that matches nothing exactly now falls back to the name as a part of the accessible
  name (Playwright named the datatable checkbox "Select Item 1 Choose a Row" where `read_page` showed
  "Select Item 1"); several matches still ask for an index.

### Verified

- `uv run pytest` (charters, options, outputs; `tests/test_lightning_dom.py` runs a local Chromium on shadow-DOM
  pages and is skipped without one) and `claude plugin validate .`.
- Live, first run through the plugin (`/certinia-i18n-explorer:i18n-explore --charter TS-01 --lang fr:fr_CA
  --max-tool-calls 120 --max-minutes 30`, headless, from the working folder): the server connected (the session listed its
  15 tools) and the forked explorer used them; both passes ran (6 checkpoints each, pass 2 got the pass 1 references); `finish`
  restored `en_US:en_CA` (read back); the `SubagentStop` hook recorded the model and effort level; no frontdoor
  URL, `otp`, `sid` or session id in the run folder. The agent did not enter hours: `read_page` gave it no grid
  structure (the bug above); it clicked hour cells by index and typed, and reported the project row's cells as
  read-only (a lock icon). Whether that row is editable, or hours go on task rows ("Add Task", as the user guide
  shows), is not verified. Nothing was Saved, so the cleanup deleted nothing, and the week was empty after the
  run. Its `submit-dialog` checkpoint is the "Unsaved changes" dialog (the agent chose "Continue Editing"), not
  the Submit dialog. That run used 0.4.0 before the fixes above.
- Live, after the fixes, driving the server's `Explorer` (role `resource`, no `--lang`, nothing saved):
  `read_page` shows the dialog (searchbox, datatable rows, checkboxes, Cancel / Create) and the Timesheet Entry
  tree grid (column headers, hour cells, "View Additional Actions"); "dialog open" is yes while the modal is
  open; the datatable checkbox is checked by `click` with the name `read_page` shows.
- Live, a second run through the plugin with the fixes (`--charter TS-01 --lang fr:fr_CA --headed`, default
  budget): both passes, 8 checkpoints each, language restored, `observed` recorded, no secret in the run folder;
  the agent added the row in 10 calls without a screenshot (the first run: 26) and opened the row menu and
  "Add Tasks". It could not enter hours: the project has no task the staff user can see (a data problem of the
  sandbox), so nothing was Saved and the real cleanup delete is still only covered by mocked tests.

## [0.3.0] - 2026-12-07

### Added

- Two passes in one run: `start_run --role ROLE --lang <LanguageLocaleKey>:<LocaleSidKey>` (for example
  `fr:fr_CA`, validated against `languages.yaml`; the target must not be English). Pass 1 is the
  English baseline (`en_US:en_CA`: English with the Canadian formats the real users have), pass 2 the target language. Without `--lang` a run is as in 0.2.0: one pass,
  the user's language untouched, no cleanup.
- Agent tool `checkpoint(name)`: saves the page text, the URL and a screenshot (`checkpoints/p<N>-<name>.txt`,
  `screenshots/checkpoint-p<N>-<name>.png`; not counted against the screenshot budget). In pass 2, a checkpoint
  with a name used in pass 1 returns the English text of that state; an unknown name says there is no reference.
  A name is used once per pass.
- Agent tool `next_pass`: cleans the data, switches the user to the target language, opens the start page through a
  fresh frontdoor URL in the same browser context and checks that `<html lang>` shows the language. It returns the
  checkpoint names of pass 1. A second call is refused.
- Data cleanup before each pass: the `resource` user's own Saved `pse__Timecard_Header__c` records whose week
  contains today are deleted by Id (the Contact is found by `pse__Salesforce_User__c`; timecard splits go with their
  header). The week is scanned first: a timecard in any other status stops the pass with the Ids and their statuses,
  and nothing is deleted. Ids and counts are in the trajectory (`cleanup`) and `run.passes[].deleted_timecards`.
- The saved language/locale goes back on every way out: `finish` (before its result is built, so a failed restore
  reaches the agent), a new `start_run`, a start that fails, the end of the agent (the `SubagentStop` hook), and
  the server's shutdown. A restore that fails is in the result, in `findings.json` and in the report, and the next
  run with `--lang` refuses to start (it would save the wrong language as the original). Best effort: a server
  process that Windows kills, or a machine that loses power, restores nothing; the crash state file is later.
- A finding's evidence screenshot comes only from its own pass (the URLs of a Salesforce page are the same in both
  languages).
- Trajectory events, findings and the report say which pass they belong to: `pass` and `pass_lang`
  (`<LanguageLocaleKey>:<LocaleSidKey>`); a finding also has `checkpoint`.
- Findings schema 1.5.0 (optional fields only; see `docs/findings-schema.md`).

### Changed

- The frontdoor secrets of every opening of the org are redacted, not only those of the latest one.
- `agents/*.md`: only the `tools:` line (the two new tools; the runtime and the tests require it). The prompt
  bodies are unchanged, so they still describe the upstream fr/en site comparison; the two-pass flow is taught by
  the results of `start_run`, `checkpoint` and `next_pass` and by their descriptions (`texts/tools.yaml`).
  The skills' bodies are fixed by a test; only `argument-hint` changed.

### Fixed

- The agents listed their tools under the upstream prefix `mcp__plugin_i18n-explorer_explorer__`, so
  `/i18n-explore` of this plugin (`certinia-i18n-explorer`) would start the agent with none of the server's
  tools. The prefix is now `mcp__plugin_certinia-i18n-explorer_explorer__` (agents, test, README,
  getting started). Broken since the fork (0.1.0).
- The agent's instructions described the upstream bilingual site (find the language switch, compare EN/FR
  side by side). They now describe the Salesforce run: two passes, `checkpoint` / `next_pass`, what the
  agent may change (Save yes; Submit only up to its dialog, then Cancel; no Recall/Approve/Reject/Delete),
  and how to fill the finding fields when the URLs are the same in both languages. Descriptions of the
  plugin, agents and skills no longer speak of a bilingual English/French website.

### Verified

- `uv run pytest` (unit tests with a mocked `sf` and a stub browser: option parsing, the cleanup, the pass state
  machine, restore on finish, close, end of agent and a failed start, a failed restore) and `claude plugin validate .`.
- Live on the sandbox (headless, driven through the server's `Explorer`, not the plugin's MCP path): a run with
  `--lang fr:fr_CA` for `resource`. The user's language read back before (`en_US:en_CA`), `en_US:en_US` in pass 1,
  `fr:fr_CA` in pass 2, `en_US:en_CA` after `finish`. The page title was "Home | Salesforce", then "Accueil |
  Salesforce" with `<html lang="fr">`. One checkpoint in each pass: pass 2 returned the pass 1 text, a new name
  said there was no reference, a second `next_pass` was refused. The run folder holds no frontdoor URL, `otp=`
  or session id. (This check ran with an `en_US:en_US` baseline; it was changed to `en_US:en_CA` afterwards,
  covered by unit tests, not re-run live.)
- The cleanup live: only the scan. The week had no timecards, so it was checked as "nothing to delete"; no record
  was deleted. A real delete, and a blocked week, are covered by the mocked tests only.
  `sf data delete record --help` confirms the flags used (`--sobject`, `--record-id`).

## [0.2.0] - 2026-12-07

### Added

- A Salesforce run: `start_run --role ROLE [--start PATH]` opens the org of `config/run.yaml` as the
  role through a one-time frontdoor URL (`sf_auth.frontdoor_url`), at `/lightning/page/home` by
  default. The upstream mode with a base URL is unchanged.
- The org lock: the main frame stays on the org's `my.salesforce.com`, `lightning.force.com` and
  `file.force.com` hosts (the hosts the login and the home page go through). Links, new tabs and
  redirects out of the org are refused, and the action's result says so.
- Setup is off limits (`/lightning/setup/`, `/setup/`, `/ui/setup/`, `*.salesforce-setup.com`), and so
  is `/secur/logout.jsp`, with a refusal of their own.
- Settle in a Salesforce run, after every action including `fill`: no visible spinner (searched into shadow roots), no XHR/fetch in flight,
  an unchanged DOM for 500 ms and content in `<main>`, at most 30 s. At the cap the result says the page
  was still loading; the trajectory records `settle` per call.
- Toasts: every toast an action raised is added to its result (kind, title, message) and to the
  trajectory (`toasts`).
- The frontdoor URL and its token never reach a result, the trajectory, `findings.json` or
  `report.md`: an open failure has a fixed message, and login URLs and the token are redacted.
- Verified live on the sandbox (read-only): the first `read_page` after the start has the Timesheet
  Entry content, the SharePoint link and Setup are refused, the "Today" toast is collected, and the run
  folder holds no frontdoor URL or token. Driven through the server's `Explorer`, not the plugin's
  MCP path. Not checked live: toasts and settle after a write, `fill`, the hours grid.

## [0.1.0] - 2026-11-30

### Added

- Forked from i18n-explorer 0.6.2 as `certinia-i18n-explorer` (plugin, marketplace and
  Python package `certinia_i18n_explorer` renamed, so it installs next to i18n-explorer).
- `python -m certinia_i18n_explorer.sf_auth check`: auth preflight of the sf CLI roles in
  `config/run.yaml` of the working folder (alias exists, live API call, right and active user).
- `sf_lang.LanguageSwitcher`: switches the `LanguageLocaleKey` and `LocaleSidKey` of a role's
  own User record through the API for the language passes of a run, reads the pair back and
  restores the original pair on exit, also after an error (restoring twice is safe). Before any
  write it checks the pair against the active values of the org's User picklists (describe) and
  that the alias's user is the username of the run config.
- `languages.yaml`: per language a default locale, `expect: full | partial | none`, notes and
  source. Certinia publishes no list of languages it is translated into: its current help says
  PSA ships no translations in the managed package, and customers translate the packaged custom
  labels with the Translation Workbench
  ([source](https://help.certinia.com/main/2026.3/Content/PSA/Features/Translations/Setup_Translations.htm)).
  The config therefore lists the 18 languages active in the sandbox (the Salesforce fully
  supported set): `en_US` as `full`, the others as `partial` (Salesforce platform strings only).
  `fr` defaults to the `fr_CA` locale.
- `sf_auth.frontdoor_url(role, instance_url, run, path)`: the entry point that opens Salesforce
  for a role. It checks the role (network errors and timeouts are retried 3 times) and returns a
  one-time frontdoor URL from `sf org open --url-only`, never printed or logged. It never logs in
  by itself: on `not-logged-in`, `re-login` or `wrong-user` it raises `AuthError`, whose message
  names `sf_auth check --fix` and the manual `login web` command.
- `sf_auth check --fix [--browser chrome|edge|firefox]`: for each role that needs a login, says
  what is wrong, warns to log out of Salesforce in the browser first (else the alias can get
  another user), waits for Enter, runs `sf org login web` and checks the role again. Without a
  console on stdin (CI, a tool shell, `< NUL`) it does not wait: it prints the fix commands and
  exits 1. `check` without `--fix` is unchanged.
- `examples/run.yaml`: an example run config with both roles, `resource` (staff) and `approver`
  (manager), and the alias names `certinia-staff` / `certinia-manager`.

### Removed

- `tests/test_browser_integration.py`: it needed i18n-explorer's demo site on `localhost:5001` and was
  always skipped in the fork. An end-to-end test against a self-served page comes back with the
  Salesforce browser layer (`docs/backlog/no-end-to-end-browser-test.md`).

## [0.6.2] - 2026-10-19

### Fixed

- `/i18n-explore` could still fail at once with "Agent 'i18n-explorer:explorer' would be
  spawned with zero tools" on a ready environment, in about 1 headless run in 12. The
  agent gets only the tools of the MCP servers connected when the prompt goes through.
  Claude Code holds the prompt until the `SessionStart` hooks finish, but waits only 5 s
  for the plugin's server, and that window can start before the server process does.
  When the server competed for the CPU at session start, it missed the window.
  The `SessionStart` hook now waits, after its sync, until the session's server has
  answered its first `tools/list`:
  - The server writes marker files in the plugin's data folder, `ready/<session ID>.starting`
    and `.ready`, and removes them when it exits.
  - The hook waits at most 30 s. It stops after 5 s when no server process of the session
    has started (a disabled server, an in-session `/resume`), so a server process that
    starts more than 5 s after the hook's sync is not waited for. The server normally
    starts within 0.1 s of the hook.
  - Once the session's own server has started, only its own `.ready` counts, so sessions
    started together do not release each other's hooks.
  - It never fails the session start.
  - With a server whose imports were held back on purpose by 7 to 20 s, the agent got its
    tools in each test run, headless and interactive; before the change it was refused
    from 7 s on.
- The server loads Playwright and jsonschema only when a run starts, so it answers Claude
  Code's handshake about 0.1 to 0.3 s sooner. The hook's warm-up after an install also
  imports both.

### Changed

- README troubleshooting: for "zero tools", the hook's wait is described, and users who
  still see the error can raise Claude Code's own wait with `MCP_CONNECT_TIMEOUT_MS`.

## [0.6.1] - 2026-10-16

Documentation only; no change to the plugin's behaviour.

### Changed

- The README's preset figures are measured again, all four presets on the same day with
  plugin 0.6.0: three runs of each on the sample site plus one on its bug-free version.
  Known problems found: default 18 to 19 of 21, quick 15 to 17, Opus low 20 in every run,
  Opus medium 21 in every run. Cost per run about $0.29, $0.17, $0.55 and $0.76; duration
  about 2, 1.5, 2.5 and 3.5 minutes. The Opus presets reported no false positives; the
  Sonnet presets occasionally flag an ISO date on a French page, which is valid in Canadian
  French.

### Fixed

- The README's Output section now gives the findings schema version as 1.4.0, the version
  0.6.0 writes; it still said 1.3.0.

## [0.6.0] - 2026-10-16

### Added

- Two Opus presets: `/i18n-explore-opus-low` and `/i18n-explore-opus-medium` take the same
  arguments as `/i18n-explore` and run the `explorer-opus-low` and `explorer-opus-medium`
  agents, the same agent on `claude-opus-5-5` at effort `low` and `medium`. The default and
  quick presets are unchanged. A test fails unless all four agents have the same
  instructions, tools and turn limit; only the name, description, model and effort level
  may differ.
- The `report.md` of an Opus run says that it used an Opus preset, which uses a
  subscription's usage limits faster and takes longer. The quick notice is unchanged, and an
  agent that does not match the preset is flagged for every preset.
- The README's preset table has all four presets. Its figures were measured again in 0.6.1.

### Changed

- Findings schema 1.4.0: `run.preset` also accepts `opus-low` and `opus-medium`. Existing
  documents stay valid.
- The `SubagentStop` hook also records the Opus agents.
- `examples/sample-report` is replaced with a default-preset run of 0.6.0 on the sample site.

## [0.5.3] - 2026-10-14

### Fixed

- On Windows, a new session could not start the server after a plugin update while another
  session was still running it: the update rewrote the console-script launcher
  `Scripts\i18n-explorer-mcp.exe`, which Windows does not let anyone replace while it runs.
  The `SessionStart` hook's sync failed without a stamp, the server's `uv run` failed before
  it started, and `/i18n-explore` reported "spawned with zero tools". The server now starts
  with `python -P -m i18n_explorer`, so a version bump rewrites only files that nothing holds
  open. `-P` keeps the user's project folder off `sys.path`, as the launcher did. An update
  that changes a dependency still fails this way while another session runs the server.

### Changed

- The `i18n-explorer-mcp` console script is gone. Updating to this version from an earlier
  one still needs the other sessions closed once: their servers run the old launcher.

## [0.5.2] - 2026-10-14

### Fixed

- The origin lock is set from the URL the start page lands on after redirects, not from the
  base URL as typed. A run started at `https://canada.ca` now works on `https://www.canada.ca`,
  where the site redirects; before, every click to a `www.canada.ca` page was refused.
- A host and its `www.` form count as the same site (`example.ca` and `www.example.ca`), for
  the same scheme and port. Other subdomains are still refused. Default ports are normalized,
  so `https://example.ca:443/` is on `https://example.ca`.
- An HTTP redirect from an allowed URL to another site no longer gets past the lock. After a
  `navigate`, click, key press or new tab lands outside the lock, the browser goes back to the
  page it was on, the URL is recorded as a blocked navigation, and the agent is told the page
  redirected off the site. The request to the other site is still sent.

### Changed

- `findings.json` records the base URL's origin as typed (`run.typed_origin`) and the origin
  the lock uses (`run.effective_origin`): findings schema 1.3.0, two optional fields that every
  0.5.2 run writes. `report.md`
  shows the effective origin, and the typed one when it differs.

## [0.5.1] - 2026-10-09

### Changed

- The README and the getting-started guide install the plugin with `--scope local`, from the
  folder it is run in: sessions in other folders do not load it, so they do not run its
  `SessionStart` hook and do not keep its Python environment in use during an update. The
  guide creates the working folder before the install, and update and uninstall run from it.
- The preset figures in the README are measured again with 0.5.0 (three runs of each preset
  on the sample site, headless, 1920×1080): default 18 to 19 of 21 known problems, quick 14
  to 16, no false positives. `examples/sample-report` is replaced with the first default run
  of that measurement.

## [0.5.0] - 2026-10-08

### Added

- The `--headed` option opens the browser in a visible window, so you can watch the agent.
  Do not click or type in that window during the run: it can disturb the agent.
- The `--viewport WIDTHxHEIGHT` option sets the viewport, from 320x240 to 3840x2160, for
  example `--viewport 1366x768`. It changes only the window size, not the device (no touch,
  no mobile user agent).
- The browser is recorded in every run's outputs: `run.browser` in `findings.json` (findings
  schema 1.2.0, an optional field: browser name, version, Playwright version, mode and
  viewport), a Browser row in `report.md`, and the `start_run` entry of `trajectory.jsonl`.

### Changed

- Headless and headed runs both use Playwright's full Chromium build instead of the
  headless shell, so their results are comparable. The `SessionStart` hook installs it after
  an install or update, with `playwright install --no-shell chromium`. The full build takes
  more disk space than the shell: about 350 MB on disk for the locked Playwright version.
- The default viewport is 1920×1080 instead of 1280×800, in both modes (see `--viewport`). Findings,
  screenshots and truncation checks of 0.5.0 runs are not directly comparable with older
  reports, including `examples/sample-report` (a 0.3.0 run at 1280×800).

## [0.4.2] - 2026-10-07

### Changed

- The plugin installs its browser itself. After an install or update, the `SessionStart`
  hook runs `playwright install --only-shell chromium` from the plugin's environment, so
  the Chromium build always matches the locked Playwright version. The manual
  `uvx … playwright install chromium` step is gone from the README and the guide; the
  server's "Chromium is not installed" message stays as a fallback. A failed download
  leaves no stamp, and the next session start tries again.

### Fixed

- Installs on slow networks no longer fail on timeouts:
  - The `SessionStart` hook has a `timeout` of 1800 s instead of the default 600 s.
  - The hook raises uv's read timeout (`UV_HTTP_TIMEOUT`) to 120 s unless it is already
    set. Connection timeouts keep their defaults, so a blocked network fails fast instead
    of holding every session start.
  - Claude Code starts the plugin's server in parallel with the hook, with a 30-second
    start timeout that a plugin cannot change, and does not reconnect a failed local
    server. The guide's `settings.local.json` now also sets `MCP_TIMEOUT` to 300000 (5
    minutes); the README shows the setting, and the troubleshooting says to reconnect from
    `/mcp`.
- 0.4.1 said the server connects only after the `SessionStart` hook. A debug log shows
  that Claude Code starts it in parallel with the hook; the server's `uv run` waits for the
  hook's sync. The docs and the hook's docstring are corrected. On a cold start with an
  empty uv cache and browser folder (Python 3.14 was already on the machine), measured:
  the server connected after 14.6 s, the hook (with the browser download) finished after
  about 28 s, and the prompt waited for it.

## [0.4.1] - 2026-10-07

### Added

- [Getting started](docs/getting-started.md): a step-by-step setup guide for Windows, from
  installing the tools and getting Git access to the private repository to a first report.

### Fixed

- The first `/i18n-explore` after an install or update could still fail with "Agent
  'i18n-explorer:explorer' would be spawned with zero tools". The `SessionStart` hook
  installed the environment, but the server started only after the hook and needed a few
  seconds on fresh files, since no bytecode was compiled. After an install or update the
  hook now also compiles the environment's bytecode and imports the server once. On a cold
  install on Windows, measured: the hook takes 13.4 s instead of 11.4 s, and the server's
  first start 1.2 s instead of 3.1 s. Other session starts are unchanged: a stamp file
  keyed on `uv.lock` skips the warm-up.
  The server still connects after the hook, so a command typed at once can still miss
  it; `/mcp` shows when it is connected.

## [0.4.0] - 2026-10-05

### Changed

- The MCP server runs on Python 3.14 instead of 3.12 (`requires-python = ">=3.14,<3.15"`).
  The locked package versions are unchanged. uv 0.9.0 or later is required, the first
  release that installs Python 3.14.0; uv downloads Python 3.14 if it is missing.
- Existing installs rebuild the server's environment on 3.14 at the next session start,
  with no manual steps: the `SessionStart` hook's `uv sync` replaces the 3.12 environment.
  On Windows, close other Claude Code sessions that use the plugin first; while one of
  them runs the old server, its environment cannot be replaced and the server fails to
  start until the next session start after they are closed.

## [0.3.0] - 2026-10-05

### Added

- A quick preset: `/i18n-explore-quick` takes the same arguments as `/i18n-explore` and
  runs the `explorer-quick` agent, the same agent on `claude-sonnet-5-5` at effort
  `medium` instead of `high`. On the sample site it found 16 to 18 of 21 known problems
  in three runs, against 19 in every run for the default, in about two thirds of the
  time and usage. A quick run's `report.md` says that it used the quick preset. A test
  fails if the two agents differ in anything but name, description and effort.
- Every run records its preset and the configured model and effort level, and the
  model and effort level the agent actually used. A `SubagentStop` hook (type `mcp_tool`)
  calls the server's new `record_agent` tool when the agent stops. The agent's name and
  its effort level come from the hook input; the models and effort levels per API
  response are counted from the agent's transcript, whose format is internal to Claude
  Code. A value that cannot be read is recorded as null and shown as "not observed".
  `report.md` shows both values, and flags an agent that does not match the preset.
- Findings schema 1.1.0: optional `run` fields `preset`, `effort_configured` and
  `observed`. Existing fields are unchanged.

### Unchanged

- The default preset: `claude-sonnet-5-5` at effort `high`, with the same prompt.

## [0.2.0] - 2026-10-01

### Changed

- The explorer agent runs on `claude-sonnet-5-5` at effort `high` (`effort: high` in
  `agents/explorer.md`), instead of `claude-sonnet-5` at the session's effort. On a
  reference site with known problems, `claude-sonnet-5` found 14 to 17 of them, and
  `claude-sonnet-5-5` at effort medium 16 to 18. At effort high it found 19 in each of
  three runs, as many as the original prototype. The prompt is unchanged.
- `report_finding` records the bare `data-testid` when `element` holds exactly one testid
  written as `[testid=X]`, `testid=X` or `<role> [testid=X]`, the notation the browser
  tools use. Agents sometimes copied it, which made findings harder to match by element.
  Other values are kept as given; `trajectory.jsonl` keeps what the agent sent. The
  findings schema is unchanged (1.0.0).

### Fixed

- A run could fail at once with "Agent 'i18n-explorer:explorer' would be spawned with
  zero tools" right after an install or update. The MCP server was still installing its
  Python environment when `/i18n-explore` started the agent. A `SessionStart` hook now
  runs `uv sync` for the server's environment, and Claude Code holds the first prompt
  until it finishes. When the environment is current, the hook takes a fraction of a second.

## [0.1.0] - 2026-09-28

### Added

- `/i18n-explore <base-url>` skill that runs the explorer agent in its own context and
  returns a short summary with the path to `report.md`.
- Explorer agent (`claude-sonnet-5`) limited to the plugin's browser tools.
- MCP server with browser tools (navigate, read_page, screenshot, click, fill, select,
  press, inspect, page_info), `report_finding`, `finish` and `start_run`.
- Budget enforced by the server: tool calls, screenshots and time, with a wrap-up
  warning at 90% and only `report_finding` and `finish` accepted at 100%.
- Navigation locked to the origin of the base URL.
- Findings schema 1.0.0 with field-level validation errors.
- Run output: `report.md`, `findings.json`, `trajectory.jsonl` and `screenshots/`,
  rewritten after every finding so an interrupted run keeps what it found.
- Coverage per language, taken from the trajectory.
