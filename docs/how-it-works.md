# How it works

The logic lives in the MCP server; the command and the agent stay thin.

```text
/i18n-explore --usecase UC-01 --lang fr:fr_CA     skill: skills/i18n-explore/SKILL.md
(-sonnet-high, -opus-low, -opus-medium: same, other agent)
        │  runs in a separate context (fork)
        ▼
explorer agent                  agents/explorer.md (Sonnet 5.6, effort medium); the presets differ in model and effort only
        │  tool calls           tools: this plugin's MCP tools only
        ▼
MCP server "explorer"           server/certinia_i18n_explorer/, Python, started by uv
        │                       (passes, cleanup, language, budget, org lock, validation, outputs)
        ▼
Chromium (Playwright)  ──►  Salesforce sandbox (opened with a one-time login link from the REST API, as the run's role)
MCP server  ──►  Salesforce REST API (the cleanup and the language switch, with each role's own token)
```

**How the server talks to Salesforce.** The sf CLI gives each role's access token (`sf org auth show-access-token`,
which also refreshes a stale one); the tokens of the run's roles are fetched in parallel while the browser starts.
Everything else is direct REST calls from the server (about 0.3 s each, against 4-12 s per sf CLI call): the
cleanup, the language switch and the browser's one-time login link (`/services/oauth2/singleaccess`, the endpoint
`sf org open` uses, after a check that the token belongs to the configured, active user of a sandbox). The
token is fetched once per role per run, kept in memory only and never written anywhere: it is redacted from
every output. An expired token is refreshed once; if that does not help, the pass stops and says to run
`/i18n-setup`. A read is retried on a network error; a write never is.

## The run cycle

A run with `--lang` has two passes. The language belongs to the Salesforce user, so the two versions cannot
be open side by side: the passes run one after the other, and the server compares them through checkpoints.

1. **`start_run`** reads the use case and the run config, starts the browser, checks the target language
   against the org, and saves the user's own language and locale. It opens Salesforce on the home page as the
   use case's role (a one-time link from the REST API; the server never logs in by itself).
2. **Pass 1, the English baseline.** The server **cleans the week** (below), sets the user to `en_US:en_CA`
   and checks `<html lang>`. The agent follows the use case and calls `checkpoint(name)` at the states worth
   comparing (an empty timecard, a dialog, a saved timecard). The server stores each checkpoint's page text,
   URL and screenshot.
3. **`next_pass`.** The server cleans the week again, switches the user to the target language and reopens
   Salesforce. The agent repeats the use case with the same checkpoint names; a checkpoint returns the
   page text and the English text of that state as a reference.
4. **`finish`** ends the run with the agent's summary, the use case steps it did not do and the rows it
   deleted, and **restores** the user's own language and locale.
   The restore also happens when the agent stops without `finish`, on an error and at shutdown. If it
   fails, the report and `findings.json` say so, and the next run with `--lang` refuses to start.

The agent reports each confirmed problem with `report_finding`, in the pass where it sees it, naming the
checkpoint when it made the finding at one. A finding about the English version names a checkpoint of pass 1.

**The cleanup of the week** (before each pass) brings the run user's own current week to "nothing visible":
Saved and Rejected timecards are deleted; a Submitted one is rejected by the manager role through the REST
API (the run user's `Manager`, matched to a role of `config/run.yaml`) and deleted; an Approved one is adjusted
to Canceled in Timesheet Entry; a Canceled one stays. Anything else stops the pass. Every check comes
before the first write, and writes are by Ids the scan found. See [What a run changes in the sandbox](getting-started.md#what-a-run-changes-in-the-sandbox).

## The agent

The agent is a QA tester for the target language of Certinia PSA. The use case decides what it does;
its prompt fixes what it may change (Save; Submit only if the use case says so; never Recall, Approve or
Reject; never another week; delete only the rows the use case says, or an unsaved row it added that blocks a
Save) and how it works: start
with `read_page`, move by clicking what it shows, take a screenshot only when layout matters. It has no
access to files, the shell or the web outside the browser. The four agents (`explorer`, `explorer-sonnet-high`,
`explorer-opus-low`, `explorer-opus-medium`) have the same instructions and tools; only the model and the
effort level differ, and a test fails if they drift apart.

## The browser layer

Tools: `navigate`, `click`, `fill`, `select`, `press`, `read_page`, `screenshot`, `inspect`, `page_info`
(drive and read the page), `checkpoint`, `next_pass`, `report_finding`, `finish`, and `start_run`.
`record_agent` is called by the plugin's `SubagentStop` hook, not by the agent.

- **Org lock.** The main frame may only be on the org's own domains (from the instance URL). Setup
  (`/lightning/setup/`, `/setup/`, `salesforce-setup.com`), log out and the old Time Entry page
  (`/lightning/n/pse__Time_Entry`; the timesheet is the Time Entry tab of the home page) are refused,
  also after a redirect or through a link.
- **Settle.** After every action the server waits until no spinner is visible, no XHR is in flight, the page
  has stopped changing and `<main>` has content, with a 30 s cap. A request of a closed page or a removed frame,
  or one sent more than 30 s before the wait began, does not count.
- **Toasts.** Toasts disappear in seconds; the server collects them and adds them to the result of the action.
- **Native dialogs.** A browser `alert`, `confirm`, `prompt` or "leave this page?" (`beforeunload`) that an action
  raises is accepted, as a person who meant the action would (a prompt keeps its default text). The result of
  the action names each one, with its text; a `beforeunload` is marked as Chrome's own text, not the
  application's. Each is also recorded in `trajectory.jsonl` (`native_dialogs`).
- **Reading the page.** `read_page` walks open shadow roots and slots (Lightning's components are behind them),
  and prints the selected rows and the states of the controls. It is capped at 16,000 characters.
- **Grid cells.** A target of `click`, `press`, `fill` or `inspect` can be a cell: `row` (text in the row)
  plus `column` (the header's visible text). `fill` with a cell enters a value in one call (opens the editor,
  types, commits, and returns the cell's new value). `fill` with a `{row}` target (no column) and `values`
  (column -> value) enters several cells of that row in one call, in the given order, and stops at the first cell
  that does not take its value (the cells before it stay filled).
- **Checkpoints.** `checkpoint` saves the page's text, URL and a screenshot, and returns the text as `read_page`
  does (so no extra `read_page` is needed), then, in pass 2, the English reference.
- **Secrets.** The login link and tokens are removed from every result and trajectory line.
- **Budget.** The server counts tool calls, screenshots and minutes up to `finish`, tells the agent to wrap up from
  90% of a limit (the report says so), and ends the run's actions at 100%.
- **Browser.** The same full Chromium build, headless or headed (`--headed`); 1920×1080 unless `--viewport` is
  given; timezone America/Toronto. The browser's own language (`navigator.language`, `Accept-Language`) follows the pass: `en-US` in pass 1, then the target locale (`--lang de:de_DE` gives `de-DE`, `fr:fr_CA` gives `fr-CA`); a new pass opens a new browser context. The page's language still comes from the Salesforce user.

## The use case

`usecases/<ID>.md` of the working folder: a front matter with the `role`, a heading `# <ID> <title>`, and a
free-text body. The server validates it at `start_run` (`usecases check` validates all of them) and gives
the body to the agent at `start_run` and `next_pass`. Its error messages are for testers: each names the file and
line, what was found and what to write instead. See [Write your use case](getting-started.md#step-6-write-your-use-case).

## The outputs

After every recorded finding and at `finish`, the server rewrites `findings.json` and `report.md` in the run
folder, next to `trajectory.jsonl` (every call, with its arguments, result, page URL and language, pass, toasts
and budget; when the page was still loading at the 30 s cap, also the requests in flight, without their query),
`checkpoints/` and `screenshots/`. The preset, model and effort level are recorded from the start
as configured. When the agent stops, the `SubagentStop` hook passes the agent's name, effort level and
transcript to the server, which counts the API responses per model and effort level there, and
rewrites both files; a value that cannot be read is "not observed". Coverage comes from the
trajectory: per pass the checkpoints, the dialogs by title, the toasts and the counts of calls, not what was missed.
The steps not done and the rows deleted are the agent's word (`finish`): the server does not recognise a Delete.
`finish` ends the run also when a list is missing or malformed; the report then says it was not reported.

## The server's start

Claude Code starts a small launcher (`server/certinia_i18n_explorer/launcher.py`, standard library only), which
needs nothing but Python. It answers Claude Code at once with the server's tool list and starts the server itself
with `uv run … python -P -m certinia_i18n_explorer` (not a console script: Windows cannot replace a running
`.exe`), in a Python environment in the plugin's data folder that all sessions share. When the server answers, the
launcher passes every message through; a tool call before that waits up to a minute, then says the plugin is still
preparing. A `SessionStart` hook (`hooks/`) creates or updates the environment with `uv sync` before the first
prompt, installs Chromium after an install or an update, and waits until the session's server has answered,
because a forked agent gets only the tools connected when its prompt goes through; without that the run fails
with "spawned with zero tools". The server loads Playwright and jsonschema only when a run starts, so it answers
quickly.

## For maintainers

The mechanics are in the docstrings of the modules named here; this section says where to look and what is not
written anywhere else.

- **The launcher** (`launcher.py`). `.mcp.json` runs it with `uv run --quiet --no-project --python 3.14 python -I`,
  so it needs no environment. The client's first request picks the protocol era, and the child gets that request
  too, so it picks the same; when that first request is a tool call, which is held, the child gets a private
  `server/discover` in its place. Only the stateless era (`server/discover`, `_meta` on each request) gets the
  launcher's own answers; an old `initialize` handshake goes to the child. A tool call before the child answers is
  held for 60 s, then gets the "preparing" text and never runs; one writer thread owns the child's stdin (a full
  pipe never blocks the state lock), and the held calls are queued before the launcher turns ready, so no later
  tool call overtakes them. In the stateless era, a child that failed to start is started again by the next tool
  call; one still starting when Claude Code leaves is ended as a tree (`taskkill /T`: killing uv leaves its Python
  running). `launcher.json` holds the server's own
  answers, captured by `launcher_data.py`.
- **The server's environment** (`.mcp.json`, `launcher.child_command`). The child is
  `uv run --quiet --project <plugin> --locked --no-dev python -P -m certinia_i18n_explorer`: with a stale `uv.lock`
  it does not start at all; `-P` keeps the person's working folder off `sys.path`.
  `UV_PROJECT_ENVIRONMENT` puts the venv in `${CLAUDE_PLUGIN_DATA}/venv`, shared by all sessions;
  `I18N_EXPLORER_PROJECT_DIR` is the person's working folder; `PYTHONDONTWRITEBYTECODE=1` keeps the plugin folder
  clean.
- **Python and Chromium in the data folder** (`hooks/hooks.json`, `.mcp.json`, `sync_venv.tool_folders`,
  `setup.BROWSERS_DIR`). `UV_PYTHON_INSTALL_DIR` is `<data>/python` and `PLAYWRIGHT_BROWSERS_PATH` is
  `<data>/ms-playwright`, not their defaults under `AppData`: the desktop app is an MSIX package, and Windows
  redirects what it and every process it starts write under `AppData` into a private copy of its own. A Python that
  uv downloaded there was unusable (its version link pointed at the real folder, which was empty), and Desktop and
  the CLI would not see the same Chromium. `~/.claude` is not redirected. A command hook has no `env` field, so
  `hooks.json` runs the hook through `powershell.exe -Command`, which sets `UV_PYTHON_INSTALL_DIR` before uv picks
  the Python that runs `sync_venv.py` (`$ErrorActionPreference = 'Stop'`: a missing uv must fail the hook, not exit
  0); `.mcp.json` sets both for the server; `setup.py` sets `PLAYWRIGHT_BROWSERS_PATH` itself (the skill's shell
  never sees `.mcp.json`), and `setup install-chromium` installs with the environment's own Playwright, without uv.
  uv's cache stays in `AppData`: it holds no links, so Desktop just keeps a copy of its own. A venv made before
  0.18.9 keeps the Python it was made with.
- **Start-up timing** (`hooks/sync_venv.py`, `startup.py`). Claude Code waits 30 s for a server unless
  `MCP_TIMEOUT` is set; a plugin cannot set it, so `/i18n-setup` (`setup settings`) writes it into the working
  folder's `.claude/settings.local.json`. The hook's own timeout is in `hooks/hooks.json`.
- **The band above the prompt** (`hooks/progress.tsx`, `types/index.d.ts`). A hooks module: Claude Code runs it itself
  (no Node, nothing to install). It watches the agent's calls of the plugin's tools and draws two lines; it changes
  no call and no result, and when it fails the run goes on without it. It counts by the words of the results, because
  a refused call is not an MCP error. The band goes away at `finish`, when `start_run` fails and when the agent stops.
  An organization can switch such modules off (`allowManagedModsOnly`); then there is no band and the rest works.
  Seen in the terminal; not tested in Desktop. Tests: `claude plugin test .`.
- **Salesforce access** (`sf_rest.py`, `sf_auth.py`). `SfRest.frontdoor` checks the user through userinfo before
  each login link; a 403 from `singleaccess` fetches a new token and checks the user again, once (an expired token gets a 403 there,
  not a 401); a 403 that stays is a missing permission, for the Salesforce admins. `Connector.prefetch` fetches the
  roles' tokens while Chromium starts. `sf_auth.load_config` reads the run config, checks its shapes and the sandbox
  URL; the alias per role defaults to `<org>-<role>`, and a `sf_command` there replaces the plugin's sf CLI.
- **The sf CLI** (`sf_cli.py`). Salesforce's standalone build, version and sha256 pinned, in
  `${CLAUDE_PLUGIN_DATA}/sf/<version>/`, started as `node.exe run.js` (no Node or PowerShell needed), with its
  home and logins in `<data>/sf-home`.
- **Setup** (`setup.py`, `skills/i18n-setup/SKILL.md`). `setup.py` does and checks everything; the skill decides
  the order of the commands and asks the person before the ones that change Claude Code's files or remove logins
  (`setup logout` itself does not ask). `doctor` is read only and prints no token, login link or sf output. `login`
  reuses an existing login of the same user, else opens the browser; it stops without one when a login would not
  help (an inactive user, for one). `LOGIN_MINUTES` is the person's time; the checks around the browser are cut so that
  the command ends within the Bash tool's 600 s;
  `logout` removes the local logins only (it does not revoke them at Salesforce).
