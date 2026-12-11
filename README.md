# certinia-i18n-explorer

A Claude Code plugin that sends an AI agent through Certinia PSA in a Salesforce sandbox, first in
English, then in a target language (for example Canadian French), in a real browser, and writes a
report of the localization problems it finds.

The agent follows a **use case**, a short text that says what to do (for example "create a timecard
from an assignment, enter 8 hours Monday to Friday, save, submit"). It does it twice, once per
language, and compares what it sees at the same states.

New to the plugin? [Getting started](docs/getting-started.md) takes you from nothing to a first
`report.md`. [How it works](docs/how-it-works.md) explains the parts.

## What you need

- Windows 10 or 11, with PowerShell.
- [Claude Code](https://claude.com/claude-code) with a Claude subscription login. No API key.
- [Git for Windows](https://git-scm.com/download/win) (`winget install --id=Git.Git -e`): Claude Code uses it to
  download the plugin from GitHub.
- [uv](https://docs.astral.sh/uv/) 0.9.0 or later. It runs the plugin's Python 3.14 server and downloads
  Python if needed.
- Your own **working folder**: the folder you create and start Claude Code in. Nobody hands it out. It holds
  what is specific to your sandbox, and this plugin is installed for it ([Getting started](docs/getting-started.md#step-2-create-your-working-folder)
  creates it step by step; `/i18n-setup` writes the files below):

  | Path | What it is |
  |---|---|
  | `config/run.yaml` | The sandbox's `instance_url` and, per role (`staff`, `manager`), the username and, optionally, the sf CLI alias (`/i18n-setup` writes it; `examples/run.yaml` is a commented sample for writing it by hand). |
  | `usecases/<ID>.md` | Your use cases ([format](#writing-a-use-case)). |
  | `i18n-explorer-runs/` | Where the runs are written. Created by the first run. |

- No Node.js and no PowerShell 7: the plugin runs Salesforce's own sf CLI (it ships its Node) from its data folder,
  `~/.claude/plugins/data/<plugin id>/sf/`, and keeps the roles' logins beside it in `sf-home/`. `/i18n-setup`
  installs it (about 2 minutes, 250 MB), after Claude Code has started once with the plugin (that creates the
  data folder).

- Two sandbox users of your own (the Salesforce admins issue them): **staff** (enters and submits the timesheet) and **manager** (the staff user's
  People Manager; the cleanup uses it to reject a Submitted timecard).

## Install

```powershell
claude plugin marketplace add https://github.com/PLATO-Test/certinia-i18n-explorer.git
claude plugin install certinia-i18n-explorer@certinia-i18n-explorer
```

The plugin is installed for you (user scope), in every folder. Claude Code downloads it with Git from this
public repository (no GitHub account needed). Updates: see
[Update and uninstall](docs/getting-started.md#update-and-uninstall). To try the plugin without installing it,
start Claude Code with `claude --plugin-dir <a clone of this repository>`. Check with `/plugin` and `/mcp`
(`plugin:certinia-i18n-explorer:explorer` is connected).

Nothing else to install by hand: a `SessionStart` hook creates the plugin's Python environment with uv and
installs the Chromium build the plugin drives (about 350 MB), so the first session after an install or an
update starts slowly. `/i18n-setup` adds `{ "env": { "MCP_TIMEOUT": "300000" } }` to `.claude/settings.local.json`
(it lets the server's first start take longer than Claude Code's 30 seconds) and `mcp__plugin_certinia-i18n-explorer_explorer`
to `permissions.allow` (so Claude Code does not ask for each tool).

## Set up and check: `/i18n-setup`

Start Claude Code in the working folder and type `/i18n-setup`. It asks for the sandbox URL and the two users, then
writes `config/run.yaml` and a first use case (`usecases/UC-01.md`, from `examples/usecase.md`), installs the sf
CLI, adds the settings above, and logs each role in. Then it prints the `doctor` table and says what is left.

| Command | What it does |
|---|---|
| `/i18n-setup` | The whole setup; it skips what is done. Arguments `--instance-url URL --staff USER --manager USER` answer its questions. |
| `/i18n-setup doctor` | Checks and changes nothing: plugin and data folder, the working folder (not under OneDrive), uv, the Python environment, Chromium, `config/run.yaml`, the sf CLI, per role (logged in, token alive, right user, active, language, own User editable, the login link works, the staff user's Manager is the manager user), the use cases, the settings, and Claude Code's "needs login" cache. Each row is `ok`, `warn`, `fail`, `skip` or `retry`, with its fix. |
| `/i18n-setup logout` | Removes both logins from this laptop (see [Security](#security-logins)). |

The plugin reads each role's access token from the sf CLI login (kept in memory, never written) and uses it for
the one-time link that opens Salesforce, the cleanup and the language switch, so each role must be logged in once.
The login opens a browser; Salesforce reuses the browser's session, so **log out of Salesforce in it before the
second role** (the setup reports `wrong-user` when the wrong user came back). A login the machine already has
(for example under another alias) is reused without a browser. The refresh token can expire or be revoked: run
`/i18n-setup doctor` before a series of runs. A run itself never logs in: it stops and tells you to run `/i18n-setup`.

Without Claude Code, from a terminal (`$plugin` is the folder Claude Code downloaded the plugin to,
`$env:USERPROFILE\.claude\plugins\marketplaces\certinia-i18n-explorer`), from the working folder:

```powershell
uv run --project $plugin python -m certinia_i18n_explorer.setup doctor
```

The same module has `config`, `install`, `settings`, `login --role ROLE`, `language --role ROLE`,
`clear-auth-cache` and `logout` (`--help` lists their options; add `--data-dir "<plugin data folder>"` when the
data folder cannot be found). `/i18n-setup` runs exactly these.

## Run a use case

Start Claude Code in the working folder and check `/mcp`. Then:

```text
/i18n-explore --usecase UC-01 --lang fr:fr_CA
```

`/i18n-setup doctor` checks your use cases.

The run happens in a separate agent context; your session gets only a summary and the path to `report.md`.
A run takes about 5 to 10 minutes.

| Option | Default | Meaning |
|---|---|---|
| `--usecase ID` | | The use case (`usecases/<ID>.md`). It sets the role. |
| `--role ROLE` | | Without a use case: explore freely as this role. Not with `--usecase` unless it is the use case's role. |
| `--lang LANGUAGE:LOCALE` | | The target language, as `<User language>:<locale>` of `languages.yaml` (`fr:fr_CA`, `de:de_DE`); the locale is optional (`fr` means `fr:fr_CA`). Needs `--usecase` or `--role`. Without it the run is one pass, in the user's own language, and nothing is cleaned or switched. |
| `--max-tool-calls` | 120 | Browser and reporting tool calls the agent may make. |
| `--max-screenshots` | 20 | Screenshots the agent may take. |
| `--max-minutes` | 25 | Wall-clock time of the run. |
| `--output-dir` | `i18n-explorer-runs` | Where run folders are written, relative to the working folder (or absolute). |
| `--headed` | off | Shows the browser window. Do not click or type in it during the run. |
| `--viewport` | `1920x1080` | `WIDTHxHEIGHT` in CSS pixels, from `320x240` to `3840x2160`. Runs with different viewports are not directly comparable. |

The server parses and enforces these options and the budget, not the model. From 90% of a limit every result
tells the agent to wrap up; at 100% only reporting findings and finishing are accepted.

`/i18n-explore-quick` takes the same arguments and runs at a lower effort level: cheaper and faster, finds
fewer problems. `/i18n-explore-opus-low` and `/i18n-explore-opus-medium` run on Claude Opus, which uses a
subscription's limits faster. The model and the effort level are fixed per preset in `agents/`, and results
depend on them.

| | Default | Quick | Opus low | Opus medium |
|---|---|---|---|---|
| Command | `/i18n-explore` | `/i18n-explore-quick` | `/i18n-explore-opus-low` | `/i18n-explore-opus-medium` |
| Model | `claude-sonnet-5-5` | `claude-sonnet-5-5` | `claude-opus-5-5` | `claude-opus-5-5` |
| Effort level | `high` | `medium` | `low` | `medium` |

## What you get

Each run writes `<output-dir>/<YYYYMMDD-HHMMSS>-<host>/`:

| File | Content |
|---|---|
| `report.md` | Run metadata (use case, passes, the user's language and whether it was restored, preset, model and effort level, browser, budget, duration), a summary by category and severity, one section per finding, and coverage (per pass: the checkpoints and which are in one pass only, the dialogs by title, the toasts, the counts of calls). |
| `findings.json` | The same findings as data, in the [findings schema](docs/findings-schema.md) (3.1.1). |
| `trajectory.jsonl` | One line per tool call: arguments, result, page URL and language, pass, timestamp, budget. |
| `checkpoints/` | The page text of every checkpoint, per pass. |
| `screenshots/` | The screenshots, named by the tool call that took them. |

Paths inside are relative to the run folder. `findings.json` and `report.md` are rewritten after every
finding, so an interrupted run keeps what it found, with status `incomplete`. The findings come from an AI
model: runs are not deterministic, and findings can be wrong or incomplete. A person who reads both languages
must review each one. There is no example run in the repository yet.

## Writing a use case

A use case is a Markdown file `usecases/<ID>.md` in the working folder:

```markdown
---
role: staff
---
# UC-01 Create a timecard for the current week from an assignment

Open the Time Entry tab. Use Create from Assignments and pick "AI Test Tool Pilot". Enter 8 hours Monday to
Friday on the Analysis task; delete the empty task row. Save. Then Submit the timecard (the Submit dialog, confirm).
```

- The front matter has one field, `role` (a role of `config/run.yaml`).
- The id is the file name (letters, digits, `_`, `-`); the heading is `# <ID> <title>`.
- The body is free text: what to do. The agent gets it at the start of each pass and repeats it in both.
- Not in the file: the start page (a run always starts on the Salesforce home page), what to check (the agent
  always checks every kind of localization problem), and the language (`--lang`), so one use case runs for
  every language.
- Say what you want changed. The agent submits only when the use case says so; Recall, Approve, Reject, other
  weeks and Setup are always off limits. A line such as `Requires: ...` is for people, to note data the
  team must prepare.

## Safety: what a run changes in the sandbox

A run with `--lang` works as the run's role, in the sandbox only. The agent may create, Save and (if the use
case says so) Submit timecards of that user's **current week**, and delete a task row it added before the
first Save. Creating, submitting and approving that user's own timecards of the current week needs no other
OK. The org lock keeps the browser on the org's own domains; Setup, log out and the old Time Entry page are
refused.

Before each pass the server **cleans that week** (only the run user's own timecards, by the Ids it found):

| Status | Action |
|---|---|
| Saved, Rejected | deleted |
| Submitted | rejected by the manager role through the REST API, then deleted |
| Approved | adjusted to Canceled in Timesheet Entry (never saved as new) |
| Canceled | left; it stays in the sandbox for good |
| anything else | the pass stops before any change |

So a run leaves the last pass's timecard in the week (the next run's cleanup removes it) and Canceled
timecards accumulate; both are expected. The server also switches the user's **language and locale** for the
passes (English baseline `en_US:en_CA`, then the target) and restores the original ones when the run ends,
also after an error. Before the first switch it notes the original pair in the plugin's data folder
(`language-pending/<username>.json`) and removes the note once the restore is read back. If restoring fails,
`report.md` says so (`language_restored: false`), `/i18n-setup doctor` reports the role as `language` (usual and
current pair), `/i18n-setup` puts the usual pair back, and until then a run with `--lang` refuses to
start, also from another session. Tokens and login links never
reach the run folder.

### Security: logins

The logins sit in `~/.claude/plugins/data/<plugin id>/sf-home` and work like your Salesforce session: do not copy,
zip or sync that folder. `/i18n-setup logout` removes both logins from this laptop (the local auth files and
aliases; it refuses while a role's language is not put back). **It does not revoke them at Salesforce.** To do
that: Salesforce > your name > Settings > Advanced User Details > OAuth Connected Apps > Salesforce CLI > Revoke.
Do it for a laptop that is lost or handed on.

## Limitations

- Needs the sf CLI logins of both roles and a sandbox user setup like the one in `config/run.yaml`.
- `/i18n-setup` cannot pin the browser login to a user: Salesforce reuses the browser's session. It catches the wrong user after the login.
- Only the use cases of the working folder; one role per use case.
- Salesforce translates its platform strings; Certinia's own strings are English unless the org adds
  translations (Translation Workbench). Expect many untranslated findings in a fresh org.
- The budget bounds coverage: coverage lists what the agent reached, not what it missed.
- Findings need human review.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Anything is wrong | Run `/i18n-setup doctor`: it checks everything and says what to do. |
| The run stops with an auth error | Run `/i18n-setup`: it logs in the roles that need it. |
| "the sf CLI is not installed" | Run `/i18n-setup`: it installs it. |
| "no plugin data folder found" / "two plugin data folders found" | Start Claude Code with the plugin once. In a terminal, pass `--data-dir "<folder>"` to the `setup` module with the plugin's data folder: `~/.claude/plugins/data/certinia-i18n-explorer-certinia-i18n-explorer` for a marketplace install, `...-inline` for `--plugin-dir`. |
| `/i18n-explore` is not found | `/plugin` (or `claude plugin list`) must list the plugin as enabled; install it as above. If another plugin has the same command, use `/certinia-i18n-explorer:i18n-explore`. |
| "Agent … would be spawned with zero tools" | The plugin's server was not connected yet (the Python environment was still installing). Wait until `/mcp` shows `plugin:certinia-i18n-explorer:explorer` as connected and run again. If hooks are off (`disableAllHooks`), the hook cannot wait for it. |
| `/mcp` shows the server as failed | Select it and reconnect. On a first start set `MCP_TIMEOUT` (`/i18n-setup` does). Check `uv --version` in the terminal Claude Code was started from. |
| After an update, a new session starts without the server (Windows) | Another Claude Code session of this folder keeps the plugin's Python environment in use. Close it and restart Claude Code. |
| "Chromium is not installed" | The hook could not download it (network). Restart Claude Code, or run the command the message prints. |
| Every tool call asks for approval | Run `/i18n-setup` (it adds `mcp__plugin_certinia-i18n-explorer_explorer` to `permissions.allow`). |
| `--lang` is refused | The language is not in `languages.yaml`, or it is the baseline's language, or a previous run did not restore the user's language. The message says which. |
| `doctor` shows `language` | A run switched the user's language and did not put it back (the run failed to restore it, or it was stopped). Run `/i18n-setup`: it sets the usual language and locale back. |
| A run stops at once with "zero tools", and `/mcp` never shows the server starting | Claude Code may have marked the server as needing a login (`doctor`'s `mcp cache` row says so). Run `/i18n-setup`, or in a terminal `... setup clear-auth-cache` (it removes the `plugin:certinia-i18n-explorer:explorer` entry from `~/.claude/mcp-needs-auth-cache.json`), then restart Claude Code. If the entry comes back, close every Claude Code session first. |
| The cleanup stops the pass | The week holds a timecard in a status the cleanup does not handle, or a Submitted one with no manager role in `config/run.yaml`. The message lists the Ids and statuses. |
| The report's status is `incomplete` | The agent stopped before `finish` (rate limit, interruption). The findings so far are in the report. |
| `report.md` shows "used: not observed" | The `SubagentStop` hook did not run (hooks off, interrupted run) or the transcript could not be read. |
| The agent uses tools other than the plugin's | Your settings add tools to every agent (for example `advisorModel`). Turn them off for the run. |

## Development

```powershell
uv sync                  # creates .venv with the test dependencies
uv run pytest            # tests; none calls the model
claude plugin validate .
```

Versions are listed in [CHANGELOG.md](CHANGELOG.md). Notes for Claude sessions are in [CLAUDE.md](CLAUDE.md).
