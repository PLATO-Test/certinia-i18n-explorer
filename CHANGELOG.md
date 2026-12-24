# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.24.1] - 2026-12-24

### Fixed

- A long error or page text was cut before its tokens were redacted, so the first characters of a token that lay
  across the cut could stay in a result, `trajectory.jsonl` or a checkpoint. It is now redacted first. Found by a
  review with a made-up token; no real case is known.
- When the browser could not be closed at the end of a run and the user's language could not be put back either, the
  next run with `--lang` was not refused.
- After `/i18n-setup` had put the user's language back, runs with `--lang` stayed refused until Claude Code was
  restarted.
- The login of `/i18n-setup` gave 5 minutes, and Claude did not say so. It now gives 8, Claude says so before each login,
  and a login that ran out of time is started once more.
- When another Salesforce login was still open, `/i18n-setup` showed the sf CLI's error instead of saying so.

## [0.24.0] - 2026-12-23

### Added

- During a run, two lines above the prompt say which pass it is in, what it is doing, the time, how many screens it
  has saved or compared and how many problems it has found. They cost no tokens and no tool calls.

## [0.23.0] - 2026-12-22

### Removed

- The `--role` option of `/i18n-explore*`: every run needs `--usecase`, which sets the user. To explore freely,
  write a use case that says so. `/i18n-setup` and the `role` of a use case are unchanged.

## [0.22.0] - 2026-12-22

### Changed

- `/i18n-explore` (the default) runs `claude-sonnet-5-6` at effort `medium` (was `high`). In measured runs medium
  on Sonnet 5.6 found every problem that Sonnet 5.5 high had found, for about the same time and cost.
- **Findings schema 4.3.0 (minor):** `run.preset` accepts `sonnet-high`; `quick` stays in the list, but runs no longer write it.

### Added

- `/i18n-explore-sonnet-high`: `claude-sonnet-5-6` at effort `high`, the former default. It finds a few more minor
  problems and takes longer.

### Removed

- `/i18n-explore-quick`, now the same as the default: use `/i18n-explore`.

## [0.21.0] - 2026-12-22

### Changed

- All four presets run on Claude 5.6: `claude-sonnet-5-6` (default, quick) and `claude-opus-5-6` (opus-low,
  opus-medium). Efforts are unchanged. In measured runs 5.6 found more problems than 5.5 and took about a minute
  longer.
- Default limits: 200 tool calls (was 120) and 35 screenshots (was 20). 25 minutes is unchanged.
- Needs Claude Code 2.1.354 or later (`claude update`).

## [0.20.0] - 2026-12-22

### Added

- `Status` says when the agent was told to wrap up near a limit (`completed · told to wrap up near the time limit,
  coverage may be incomplete`), and `Budget used` says at which call and minute. Before, such a run was a plain
  `completed`.
- **Findings schema 4.2.0 (minor):** new optional `run.budget_used.wrap_up` (`limit`, `tool_call`, `minutes`).

### Fixed

- The budget stops at `finish`. The language restore after it still counted, so a run that finished in time could show
  `completed` together with `limit reached: time`, and `Budget used` showed more minutes than the run took.

## [0.19.1] - 2026-12-22

### Fixed

- After a tab, an iframe or a page was closed or left with a request in flight, every later action could take 30 s:
  the browser often reports no end for such a request, and the server kept waiting for it. A request of a closed page
  or a removed frame no longer counts, and a wait starts without the requests sent more than 30 s before it.

### Added

- When the page was still loading at the 30 s cap, `trajectory.jsonl` names the requests in flight (`settle.requests`:
  method, URL without its query, age; the oldest 5).

## [0.19.0] - 2026-12-21

### Added

- The report shows, under the Run table, the **use case steps not done**, each with its reason, and the **rows the
  agent deleted**; `Status` says when there are steps not done. The agent reports both to `finish` (new required
  arguments `skipped_steps` and `deleted_rows`); without a valid list the run still ends and the report says it was not
  reported.
- **Findings schema 4.1.0 (minor):** new optional `run.skipped_steps` and `run.deleted_rows`.

### Changed

- The agent deletes the rows a use case tells it to delete, saved ones too, if Salesforce lets the user. Before, it
  deleted only a row it had added and never saved, and skipped such a step. On its own it deletes only an unsaved row
  it added that blocks a Save. It still checks the selected rows before Delete, never leaves the current week, and
  never recalls, approves or rejects.
- The agent's rules, the refusal of a log out and the docs say why a run never logs out: it signs in with the saved `sf`
  CLI login, without a password or 2FA code, and could not sign in again. The report says so under the steps not done when one of them is a log out.

## [0.18.9] - 2026-12-21

### Fixed

- The plugin starts from the Claude desktop app on a machine where Python 3.14 was never installed. The desktop app
  is an MSIX package: Windows redirects what it and the processes it starts write under `AppData` into a private
  copy, and the Python that uv downloaded there could not be used ("Missing expected target directory for Python
  minor version link"), so the `SessionStart` hook and the server failed. uv's Python now goes into
  `<data>/python` and Chromium into `<data>/ms-playwright` (`<data>`: the plugin's data folder under
  `~/.claude/plugins/data`), for the hook, the server and `/i18n-setup` alike. The hook runs through
  `powershell.exe`, which sets the folder before uv picks a Python; a missing `uv` fails the hook.
- The fix for a missing Chromium (in the server's error and the `chromium` row of `doctor`) is `/i18n-setup`, which
  runs the new `setup install-chromium`: it installs with the environment's own Playwright, without `uvx`; it
  installs a build again when Playwright's completion marker outlived `chrome.exe`, ends the whole process tree at
  its timeout, and shows the download's `Error` lines.

### Changed

- The first session start after the update downloads Chromium again (about 350 MB), into the data folder, and
  Python too where no Python 3.14 is installed outside uv. The copies under `%LOCALAPPDATA%\ms-playwright` and
  `%APPDATA%\uv\python` are left alone: other tools may use them, and an existing environment keeps running on the
  Python it was made with.

## [0.18.8] - 2026-12-17

### Fixed

- `claude --resume` of a session whose server was killed no longer ends the `SessionStart` hook at once on the old
  server's startup markers, before the new server is up: a marker counts only if written since the hook started
  (less `SAME_START`), and a `.ready` older than the new server's `.starting` does not count. A stale own
  `.starting` no longer keeps the hook waiting 30 s when no server comes, nor hides another session's fresh marker
  (`--continue`).

### Changed

- `docs/releasing.md` is gone: the release steps are a ground rule in `CLAUDE.md` (maintainers).

## [0.18.7] - 2026-12-17

### Changed

- The errors about a use case file say, in plain words, what is wrong, where (the file, and the line of the
  heading), what was found and what to write instead, with an example of the lines: no `---` lines, no `role`, a
  role not in `config/run.yaml` (with its roles), `##` or no `#`, no title, a heading that is not the file name
  (change it, or rename the file), only the heading, a file name with spaces, `--usecase` with `.md` or a folder,
  a use case not found (the closest name, a `.md.txt` file). One message names a role problem and a heading
  problem of the same file together. The `use cases` row of `/i18n-setup doctor` lists the files to fix, and the
  messages under "To fix".
- The error of `start_run` puts `Usage:` on a line of its own.

### Fixed

- `--usecase uc-01` for `UC-01.md` (another case of letters, which Windows finds) says to type `UC-01`, no longer
  that the heading does not match the file name.

### Added

- `examples/sample-run/`: the text output of a real UC-01 `fr:fr_CA` run on 0.18.6, sanitised, without screenshots;
  linked from `docs/getting-started.md`.

## [0.18.6] - 2026-12-16

### Fixed

- `setup language` writes the usual language back through the REST API of the configured sandbox, as a run does
  (its user, a sandbox, read back, then the note goes), no longer with `sf data update record`, which resolved the
  alias again in whatever org its login was. A write that gets no answer is not repeated; the note stays.
- The close restores the language that a `next_pass` switched after `record_agent` or after a restore.
- Cancelling `start_run` or `next_pass` during a language switch waits for the write, so the restore comes after it.
- The errors of `start_run` (the run config) and of `record_agent` no longer show a token; keys of a JSON output are
  redacted too.
- `report.md` says the language was not restored also when the run failed before its first pass.

## [0.18.5] - 2026-12-15

### Fixed

- `setup install`: a download cut short ends in a message, not a traceback; a leftover the installer cannot remove
  is named, with a note that it can be deleted by hand, and no longer hides the real error or fails a good install;
  an incomplete `sf/<version>` folder that cannot be removed stops the install before the download; a `--version`
  check that times out says so.

## [0.18.4] - 2026-12-11

### Changed

- The comment `/i18n-setup` writes at the top of `config/run.yaml` no longer points to `examples/run.yaml`.

## [0.18.3] - 2026-12-11

### Fixed

- The first start no longer times out on a new machine: `.mcp.json` starts a launcher that needs only Python and
  answers Claude Code at once while the server starts. A tool call before the server is ready waits up to a minute.
- The `SessionStart` hook asks uv for Python 3.14, so a machine without Python downloads one, not two.

### Changed

- `docs/getting-started.md`: troubleshooting rows for a failed first start (`MCP_TIMEOUT`) and for "still preparing".

## [0.18.2] - 2026-12-11

### Added

- Production orgs are refused: `config/run.yaml` takes only a `https://<name>.sandbox.my.salesforce.com` URL, and the
  org's own answer must name a sandbox domain before the first change. `doctor` shows `sandbox` per role.
- `docs/salesforce-admins.md`: a checklist for the admins who issue the sandbox users.

### Changed

- `docs/getting-started.md` is rewritten along the install path, with a troubleshooting table.
- `README.md` is a short overview that points to the docs.

## [0.18.1] - 2026-12-11

### Changed

- Install from the GitHub marketplace by its HTTPS URL, for the user (every folder); no GitHub account is needed.
- Update: close every session, `claude plugin marketplace update`, `claude plugin update`. A commit without a new
  version is not picked up.
- `docs/releasing.md` describes how a release is cut; a test checks the version in `uv.lock`.

## [0.18.0] - 2026-12-11

### Added

- `/i18n-setup`: a skill that sets the plugin up in a working folder and checks it. Behind it,
  `python -m certinia_i18n_explorer.setup` with `doctor`, `config`, `install`, `settings`, `login --role`,
  `language --role`, `clear-auth-cache` and `logout`.
- `examples/usecase.md`: the UC-01 example.

### Changed

- **`sf_auth check [--fix]` is removed: use `/i18n-setup doctor` and `/i18n-setup`.**
- Every fix text says "run /i18n-setup"; login links are masked in output too.
- `logout` removes the logins from this laptop only; it does not revoke them at Salesforce.
- Getting started: create an empty working folder, install the plugin, start Claude Code, type `/i18n-setup`.

## [0.17.1] - 2026-12-11

### Changed

- Docs: each person creates their own working folder; the plugin is installed from the GitHub marketplace, nothing
  is cloned.

## [0.17.0] - 2026-12-10

### Added

- The language check: before a run switches a role's language, the original pair is noted in the data folder. A note
  that stays (restore failed or the run was killed) blocks a new `--lang` run until `check --fix` restores it.

### Changed

- **The sf CLI and its logins live in the plugin's data folder; no `pwsh`, no Node.js to install.**
  `python -m certinia_i18n_explorer.sf_cli install` downloads the standalone sf CLI (2.161.16).
- `sf_auth` takes `--data-dir`; a role's `alias` is optional. `login_cmd` and `default_sf` are removed; a
  `sf_command` in `run.yaml` is still run as written.
- A missing CLI: `start_run` answers `run_not_started` with the install command.

### Fixed

- Token-shaped text in an sf CLI error is masked.

### Moving an existing login

Close every Claude Code session, run `sf_cli install`, then copy `<working folder>\.tools\sf-home\.sfdx` to
`<data folder>\sf-home\.sfdx` only if that does not exist yet; otherwise log in again with `check --fix`.

## [0.16.1] - 2026-12-10

### Fixed

- The report's calls table now adds up to "Budget used" (`next_pass`, `report_finding` and `finish` were left out).

## [0.16.0] - 2026-12-10

### Changed

- The report's header and Coverage section fit a Salesforce run: the title is the use case and target language; one
  "Org" row; Coverage lists checkpoints, dialogs by title, toasts and call counts per pass.
- The trajectory records each open dialog's title (`dialog_titles`).
- `findings.json` is unchanged.

## [0.15.0] - 2026-12-10

### Removed

- **Findings schema 4.0.0 (major):** `target_url` and `en_url` are removed from findings (every finding had the same
  Lightning URL). The report drops the URL lines; `run.base_url` stays.

### Changed

- Evidence no longer matches on a page path: it is the checkpoint's screenshot or the pass's latest one.
- Agent prompts: the `target_url, en_url` bullet is removed.

## [0.14.1] - 2026-12-10

### Changed

- `fill` with `values` is described more plainly, and a `values` object put inside `target` is accepted.
- A column that is not found lists the grid's column headers.

## [0.14.0] - 2026-12-10

### Changed

- The login link comes from the REST token (`/services/oauth2/singleaccess`), not from sf CLI calls: well under a
  second instead of 13-17 s. The user is checked at every opening.
- One Salesforce connector per run; tokens are fetched in parallel with the browser start.
- `fill` takes `values` (column to value) with a `{row}` target; `checkpoint` returns the page text; `click` says
  what `index` counts.
- `trajectory.jsonl` records timings for `start_run` and `next_pass`.

### Removed

- `sf_auth.frontdoor_url`.

## [0.13.0] - 2026-12-09

### Changed

- The cleanup and the language switch call the Salesforce REST API directly instead of the sf CLI (0.2 s instead of
  3-12 s per operation). Tokens stay in memory and are redacted from every output; a redirect is never followed.
- A 401 gets one new token and one retry; a GET is retried on a network error, a write never is.

## [0.12.0] - 2026-12-09

### Added

- A `browser` test marker: `uv run pytest -m "not browser"` runs without Chromium.

### Changed

- Native dialogs (`alert`, `confirm`, `prompt`, `beforeunload`) are accepted and named in the action's result.
- **The base-URL mode for a public site is removed:** a run needs `--usecase` or `--role`.
- Findings schema 3.1.1 (descriptions only).

### Fixed

- Tokens and login URLs are redacted in every output file, not only in tool results and the trajectory.
- A native `prompt()` is answered with its default text.

## [0.11.0] - 2026-12-09

### Added

- Findings schema 3.1.0: the browser locale of each pass is recorded (`browser_locale`) in the trajectory,
  `findings.json` and the report.

## [0.10.0] - 2026-12-09

### Changed

- **Findings schema 3.0.0 (breaking):** `fr_url`, `fr_text` and the `locale` value `fr` are renamed `target_url`,
  `target_text` and `target`. New optional `run.target`.
- `report.md` takes the language from the run; `languages.yaml` gives every language an English `name`.
- The browser's language follows the pass: `en-US` in pass 1, the target locale in pass 2.

## [0.9.1] - 2026-12-08

### Changed

- Docs rewritten for Certinia PSA on a Salesforce sandbox; `docs/findings-schema.md` is at `2.2.0`.

### Removed

- `examples/sample-report/` (the upstream demo site's output).

## [0.9.0] - 2026-12-08

### Changed

- Agent prompt: Submit is allowed when the use case says so. Recall, Approve, Reject, Delete and other weeks stay
  forbidden.

### Fixed

- `next_pass`'s description now says it cleans the week whatever the status.

## [0.8.0] - 2026-12-08

### Changed

- The cleanup before each pass brings the run role's current week to "nothing visible" in every status: Saved and
  Rejected timecards are deleted, Submitted ones are rejected by the manager and deleted, Approved ones are adjusted
  to Canceled, Canceled ones are left and listed. Any other status stops the pass.
- Findings schema 2.2.0: optional `rejected_timecards`, `adjusted_timecards`, `canceled_timecards`.

## [0.7.0] - 2026-12-08

### Added

- Findings schema 2.1.0: optional `checkpoint_pass`.

### Changed

- `fill` on a grid cell (`row` + `column`) enters the value in one call.
- A click result lists the selected grid rows; `read_page` marks a record's second row element.
- A finding about the English version names a checkpoint of pass 1, also when reported in pass 2.
- Certinia's old Time Entry page (`/lightning/n/pse__Time_Entry`) is refused, like Setup.
- `read_page` is capped at 16,000 characters (was 12,000).
- Agent prompt: start with `read_page`, use `navigate` only for URLs seen in a result, check the selection before
  Delete.

## [0.6.1] - 2026-12-08

### Fixed

- The report's pass rows use the singular and the plural correctly.

## [0.6.0] - 2026-12-08

### Changed

- **Breaking:** the roles are renamed: `resource` is now `staff`, `approver` is now `manager`. Rename the keys under
  `roles:` in `config/run.yaml` and the `role` of your use cases. The sf CLI aliases do not change.

## [0.5.0] - 2026-12-08

### Added

- A grid cell as a target of `click`, `press`, `fill` and `inspect`: `row` plus `column`.
- `read_page` shows `selected` and `checked` / `unchecked` / `mixed`.

### Changed

- **Charters are now use cases:** one file `usecases/<ID>.md` in the working folder, with a front matter `role` and
  free text. `start_run --usecase ID` reads it. Check all with `python -m certinia_i18n_explorer.usecases check`.
  `--charter`, `--start`, `charters/*.yaml` and `charters.py` are removed.
- Findings schema 2.0.0: `run.charter` is renamed `run.usecase`.
- Agent prompts: the use case decides what the agent does; deleting is allowed only for a row the agent added
  before its first Save.
- `read_page` drops empty presentation wrappers.

### Fixed

- A Windows path with backslashes in `--output-dir` is no longer mangled.

## [0.4.0] - 2026-12-07

### Added

- Charters (`charters/<ID>.yaml`, `start_run --charter ID`) and findings schema 1.6.0 (`run.charter`).

### Fixed

- `read_page` now walks open shadow roots, so Lightning web components are visible to the agent.
- "dialog open" detects a Lightning modal inside a shadow root.
- A checkbox or radio drawn by SLDS no longer times out on `click`.
- A role + name target that matches nothing exactly falls back to a partial name match.

## [0.3.0] - 2026-12-07

### Added

- Two passes in one run: `start_run --role ROLE --lang <LanguageLocaleKey>:<LocaleSidKey>` (for example
  `fr:fr_CA`). Pass 1 is the English baseline (`en_US:en_CA`), pass 2 the target language.
- Tools `checkpoint(name)` and `next_pass`.
- Data cleanup before each pass (deletes the run user's Saved timecards of the current week; any other status
  stops the pass).
- The saved language goes back on every way out of a run; a failed restore is reported and blocks the next
  `--lang` run.
- Findings schema 1.5.0 (`pass`, `pass_lang`, `checkpoint`).

### Fixed

- The agents' tool prefix is `mcp__plugin_certinia-i18n-explorer_explorer__`; the old one left them without tools.
- The agent's instructions describe the Salesforce run, not the upstream bilingual site.

## [0.2.0] - 2026-12-07

### Added

- A Salesforce run: `start_run --role ROLE` opens the org as the role through a one-time frontdoor URL.
- The org lock: links, new tabs and redirects out of the org are refused. Setup and logout are off limits.
- Settle after every action, toasts in action results, and no login URL or token in any output.

## [0.1.0] - 2026-11-30

### Added

- Started from i18n-explorer 0.6.2 as `certinia-i18n-explorer`.
- `sf_auth check [--fix]`: login preflight of the roles in `config/run.yaml`.
- `sf_lang.LanguageSwitcher`: switches a role's language and locale through the API and restores them on exit.
- `languages.yaml`: the 18 languages active in the sandbox.
- `examples/run.yaml`: roles `resource` (staff) and `approver` (manager).

[Unreleased]: https://github.com/PLATO-Test/certinia-i18n-explorer/compare/v0.18.6...HEAD
[0.18.6]: https://github.com/PLATO-Test/certinia-i18n-explorer/compare/v0.18.5...v0.18.6
[0.18.5]: https://github.com/PLATO-Test/certinia-i18n-explorer/compare/v0.18.4...v0.18.5
[0.18.4]: https://github.com/PLATO-Test/certinia-i18n-explorer/compare/v0.18.3...v0.18.4
[0.18.3]: https://github.com/PLATO-Test/certinia-i18n-explorer/compare/v0.18.2...v0.18.3
[0.18.2]: https://github.com/PLATO-Test/certinia-i18n-explorer/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/PLATO-Test/certinia-i18n-explorer/releases/tag/v0.18.1
