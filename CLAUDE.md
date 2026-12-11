# certinia-i18n-explorer

Started from i18n-explorer 0.6.2; nothing is taken from it any more (its base-URL mode for a public site was
removed in 0.12.0: every run is a Salesforce run). Adapted to Certinia PSA on a Salesforce sandbox. This repo is the plugin only. It sits inside the working folder (`..`), which holds
the design and decisions (`../project/`: `design.md`, `brainstorm.md`, `team-questions.md`), the run config
(`../config/run.yaml`). The sf CLI and its logins are not in the working folder: they live in the plugin's data folder
(`sf_cli.py`). Never print or commit tokens or frontdoor URLs.
User docs (`README.md`, `docs/`) describe the Certinia tool; keep them in step with the code.

Claude Code plugin: an agent explores Certinia PSA in Salesforce (an English pass, then a target-language pass) through an MCP server
(Python, Playwright) and writes `report.md`, `findings.json`, `trajectory.jsonl` and
`screenshots/` per run. User docs: `README.md`, `docs/`.

## Layout

- `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`: the repo is its own marketplace (`source: "./"`).
- `.mcp.json`: starts `server/certinia_i18n_explorer/launcher.py` with `uv run --no-project --python 3.14 python -I`
  (standard library only, imports nothing from the package): it answers `server/discover` and `tools/list` at once
  from `launcher.json` (the server's own answers; regenerate with `python -m certinia_i18n_explorer.launcher_data`
  after a change to the tools, their texts, the version or mcp: `tests/test_launcher.py` compares), so a first start
  that still installs packages does not hit Claude Code's 30 s timeout. It starts the real server as a child with
  `uv run --project <plugin> --locked --no-dev python -P -m certinia_i18n_explorer` and, once the child answers,
  passes every line through; a `tools/call` before that is held (60 s), then answered with the "preparing" text and
  never forwarded. One writer thread owns the child's stdin (ordered, never blocking the state lock); held calls are
  queued before `ready` flips, so nothing overtakes them. The child picks the protocol era from the client's own
  first request (a held first call sends it a private `server/discover`); a later `initialize` in the stateless era
  gets the server's own refusal at once (Claude Code's fallback when its discover probe timed out). A child that
  exits before it is ready is started again by the next call; one still starting when the client leaves is ended
  with `taskkill /T` (killing uv leaves its Python running). The child writes the startup markers itself. Claude Code 2.1.346 speaks the stateless protocol (`server/discover`, `_meta` on each request).
  The server is not a console script: on Windows a running `Scripts\*.exe` cannot be replaced, so updating the
  shared venv would fail while another session runs the server. `-P` keeps the user's project folder off `sys.path`.
  The venv goes to `${CLAUDE_PLUGIN_DATA}/venv` (`UV_PROJECT_ENVIRONMENT`), the user's project folder
  comes in as `I18N_EXPLORER_PROJECT_DIR`, and `PYTHONDONTWRITEBYTECODE=1` keeps the plugin folder clean.
- `agents/explorer.md`: the agent prompt. Its `tools:` list, `model:` and `effort:` are checked against the server by `tests/test_plugin_config.py`.
- `agents/explorer-quick.md`, `explorer-opus-low.md`, `explorer-opus-medium.md`: the other presets, the same agent
  on another model or effort level. A test fails unless their body and frontmatter equal `explorer.md` except
  `name`, `description`, `model` and `effort`; edit all four files together.
- `skills/i18n-setup/SKILL.md`: `/i18n-setup` (see `setup.py` below); `tests/test_plugin_config.py` checks the module
  and subcommands it names.
- `skills/i18n-explore/SKILL.md`: the `/i18n-explore` entry point (`context: fork`, `agent: certinia-i18n-explorer:explorer`).
  `skills/i18n-explore-quick/SKILL.md` forks into `explorer-quick` and passes `--preset quick` to `start_run`.
  Presets (agent, model, effort) are in `options.py`.
- `hooks/hooks.json`, `hooks/sync_venv.py`: a `SessionStart` hook that runs `uv sync` on the server's venv,
  so the server is connected before the skill forks the explorer (else: "spawned with zero tools").
  After an install or update (stamp keyed on `uv.lock`) it also installs Playwright's full Chromium build
  (used headless and headed), compiles bytecode and imports the server once. Claude Code starts the server
  in parallel with the hook (30 s startup timeout, `MCP_TIMEOUT`; a plugin cannot raise it); the hook's own timeout is in `hooks.json`.
  Then the hook waits (up to 30 s) for the session's server: a forked skill gets only the tools connected when its
  prompt is dequeued, and Claude Code's `alwaysLoad` wait ends after 5 s. The server writes
  `${CLAUDE_PLUGIN_DATA}/ready/<CLAUDE_CODE_SESSION_ID>.starting|.ready` (`startup.py`); keep Playwright and
  jsonschema out of the server's import path, so it answers before loading them.
  The script is standard library only; a test keeps its uv options and Python request in line with the launcher's.
  A `SubagentStop` hook (type `mcp_tool`) calls the server's `record_agent` when an explorer agent stops:
  `observe.py` reads the model and effort level actually used from the agent's transcript.
- `server/certinia_i18n_explorer/`: all logic. `session.py` (dispatch, budget accounting, trajectory, outputs),
  `browser.py` (Playwright; the org lock, Setup off limits, settle, toasts and native dialogs, see
  `../project/design.md` §2), `findings.py` + `schema/findings.schema.json`, `coverage.py`,
  `report_md.py` (pure renderer), `options.py` (argument parsing), `texts/tools.yaml` (every text the agent reads).
  `sf_rest.py`: direct Salesforce REST calls (standard library only) for the cleanup, the language switch and the
  login link: `SfRest` per role (`frontdoor(path)`: `/services/oauth2/singleaccess` after an uncached userinfo
  identity check; a 403 there renews the token once; every userinfo answer, `whoami` too, must name a sandbox domain
  in `urls.custom_domain`: `check_sandbox_org`, no extra request; `load_config` refuses a non-sandbox `instance_url`), `Connector` (role -> client, one per run, collects every token
  for redaction; `prefetch` fetches the roles' tokens in parallel while Chromium starts), `cli_token` (the token
  from `sf org auth show-access-token`, once per role per run, memory only; a 401 refreshes it once). A write is
  never retried. `Session._redact` redacts every token of the run in every output.
  `sf_cli.py` (standard library only): Salesforce's standalone sf CLI (version and sha256 pinned) in
  `${CLAUDE_PLUGIN_DATA}/sf/<version>/`, started as `node.exe run.js` (no pwsh, no Node on the machine), with
  `HOME`/`USERPROFILE`/`SF_DATA_DIR`/`SF_CACHE_DIR` in `<data>/sf-home` (the logins). `data_dir` (`--data-dir`, else
  `CLAUDE_PLUGIN_DATA`, else the one folder under `~/.claude/plugins/data`), `command`, `environment`, and
  `python -m certinia_i18n_explorer.sf_cli install` (locked, sha256 checked, unpacked through `\\?\` paths with links
  skipped, `--version` checked before the folder is published). No pass-through to sf: its output holds tokens.
  `sf_auth.py`: the library for the sf CLI roles (no command line of its own): `load_config` (reads
  `config/run.yaml` from the working folder, `I18N_EXPLORER_PROJECT_DIR`, else the current directory; checks its
  shapes; the alias per role is optional, `<org>-<role>`; a `sf_command` there overrides the plugin's CLI),
  `make_runner`, `check_role`, `restore_language`, the language note, `mask_tokens` (also login links), and the
  fix texts (`FIX*`: "run /i18n-setup"). A run opens Salesforce through `SfRest.frontdoor` (`server.salesforce`
  builds the run's one `Connector` and the opener); it never logs in by itself (the server's stdin is MCP), so a
  login problem raises `AuthError` pointing to `/i18n-setup`.
  `setup.py` (standard library and PyYAML): `python -m certinia_i18n_explorer.setup [--project-dir] [--data-dir]
  doctor | config | install | settings | login | language | clear-auth-cache | logout`, the commands behind
  `skills/i18n-setup/SKILL.md` (`/i18n-setup`, runs in the session, `allowed-tools` for the venv's python and this
  module only; the skill stays thin, every decision is in `setup.py`). `doctor` is read only (rows `plugin` ... `mcp
  cache`, one `role <name>` row per role); it never prints a token, a login link or sf output; its role rows use
  `check_role(clear_note=False)`. `login` reuses an existing login (`org display` by username, then `alias set`),
  else `org login web` with `SF_WEB_OAUTH_SERVER_TIMEOUT` and a 330 s timeout, its payload dropped. `logout` only
  removes the local logins (it does not revoke). Terminal fallback: `uv run --project $plugin python -m
  certinia_i18n_explorer.setup ...` (`$plugin` as `docs/getting-started.md` defines it). `tests/sfdoubles.py`
  `FakeSf` is the sf CLI of its tests. A test fails on the old clone-path option (`--project` followed by the plugin's folder name) in the package, the texts,
  the docs and the skills (that was the path of a clone beside the working folder).
  `sf_lang.py` (`LanguageSwitcher`, REST): switches a role's own User language/locale for the passes and restores it;
  before the first switch it writes the language note (`<data>/language-pending/<username>.json`, helpers in
  `sf_auth`), removed after the restore's read-back; while a note stays, `start` refuses and `doctor` reports
  `language` (`setup language` writes the usual pair back);
  `languages.yaml` (default locale, `expect` per language) ships with the package.
  `usecases.py`: `usecases/<ID>.md` of the working folder (front matter `role` only, `# <ID> <title>`, free-text
  body), read and validated for `start_run --usecase ID` (it sets the role; a run always starts on home; the agent
  gets the body at `start_run` and `next_pass`); `... -m certinia_i18n_explorer.usecases check`.
  A target of `click`/`press`/`fill`/`inspect` can be a grid cell: `row` (text in the row) + `column` (the header's
  visible text), `browser.py` `_locate_cell`; `fill` with a `{row}` target and `values` enters several cells of a row
  in one call (`Session._fill_row`); `tests/test_grid_cell.py` enters hours in an imitation of the grid.
  `page_js.py`: `read_page` walks open shadow roots and slots (Lightning's LWC components are behind them);
  `tests/test_lightning_dom.py` checks it in a local Chromium.
  `passes.py` (`Passes`): the two passes of a run with `--lang` (EN baseline, then the target language; REST through
  `connect(role)`): the cleanup of the week in every status (Saved/Rejected deleted, Submitted rejected by the manager role through REST then
  deleted, Approved adjusted to Canceled by the injected `adjust`, i.e. `BrowserSession.adjust_approved`, Canceled left;
  see `../project/design.md` §4 "Built (brief 13)"), `next_pass`, the checkpoints and the restore. `session.py` drives
  it; every exit of a run ends in `Session._restore_language`.

## Environment

- Windows; Claude Code runs natively. Python 3.14 via uv (0.9.0 or later). Commands: `uv sync`, `uv run pytest` (`-m "not browser"`: without the Chromium tests,
  seconds instead of minutes), `claude plugin validate .`.
- Claude Code uses a subscription login; there is no API key, and nothing may require one.
- No test calls the model. The browser tests use local imitation pages; whole runs are checked live on the
  sandbox (`../project/design.md` §1).
- In Git Bash, a bare `/i18n-explore` argument to `claude -p` is rewritten into a Windows path;
  set `MSYS_NO_PATHCONV=1` or use PowerShell.
- The plugin is installed locally from this folder (directory marketplace, local scope). For a directory
  marketplace, `${CLAUDE_PLUGIN_ROOT}` is this working tree, so server changes apply on the next server start.
- Per-developer rules and the local install live in `.claude/settings.local.json` (gitignored).

## Ground rules

- Keep the agent and the skill thin; behaviour belongs in the server.
- `agents/explorer.md` is a measured prompt: change it only when the runtime requires it, and record why.
- Every text the agent reads (tool descriptions, result templates) is in `texts/tools.yaml`.
- A change to `findings.schema.json` bumps the schema version and is documented in `docs/findings-schema.md` and `CHANGELOG.md`.
- Paths inside run outputs are relative to the run folder; use `pathlib` for all paths.
- Do not show cost figures in reports.
- The version is in `pyproject.toml`, `.claude-plugin/plugin.json` and `uv.lock` (`uv lock`), and has a `CHANGELOG.md`
  entry. People install from `main` through the GitHub marketplace: a change reaches them only with a new version.
  How a release is cut: `docs/releasing.md`.
- Run output is never edited by hand. A real run may be committed later as `examples/sample-report/`
  (backlog: `docs/backlog/real-sample-report.md`); there is none now.
- Start every run whose output is committed or used for measurement
  from a neutral folder outside this repo, with the plugin installed or loaded via `--plugin-dir`.
  A run started in this repo puts this CLAUDE.md into the explorer's context.
- All code, docs and prompts are in English.
- Back every claim that something works with a command run in the session.
