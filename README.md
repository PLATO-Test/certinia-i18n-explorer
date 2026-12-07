# i18n-explorer

A Claude Code plugin that sends an AI agent through Certinia PSA in Salesforce, first in English,
then in a target language, in a real browser and writes a report of the localization problems it finds.

New to the plugin? [Getting started](docs/getting-started.md) walks you through the setup
on Windows step by step, up to a first report.

## Requirements

- [Claude Code](https://claude.com/claude-code). A Claude subscription login is enough; no API key is needed.
- Git, to install the plugin from its repository.
- [uv](https://docs.astral.sh/uv/) 0.9.0 or later. The plugin's MCP server is a Python 3.14 program that uv runs.
  uv downloads Python 3.14 if you don't have it.
- A target website with English and Canadian French versions, reachable from your machine,
  that links its two languages with a language switcher or `hreflang` alternates.

## Install

Install the plugin for the folder you will run it from, not for every Claude Code session.
In a terminal, in that folder:

```bash
claude plugin marketplace add <git-url-of-this-repository>
claude plugin install certinia-i18n-explorer@certinia-i18n-explorer --scope local
```

`--scope local` enables the plugin in this folder only, for you (it is recorded in
`.claude/settings.local.json`). Sessions in other folders do not load it, so they do not run
its `SessionStart` hook and do not keep its Python environment in use when you update it.
`--scope project` does the same for everyone who uses the folder (`.claude/settings.json`);
without `--scope`, the plugin is enabled in every session. Update and uninstall from the same
folder; `uninstall` needs the same `--scope`.

To install from a local copy, pass its folder instead of the URL, for example
`claude plugin marketplace add ./i18n-explorer` (a path must start with `./`, `../` or be absolute).

Check the install in that folder with `/plugin` (the plugin is listed and enabled) and `/mcp`
(the `plugin:certinia-i18n-explorer:explorer` server is connected).

## Setup

Nothing to install by hand. A `SessionStart` hook creates the plugin's Python environment
with `uv`, in the plugin's data folder, and keeps it up to date when a session starts or
resumes. After an install or an update it also installs the Chromium build that the
plugin's Playwright version drives (about 350 MB on disk). Claude Code holds your first
prompt until the hook is done, so the first session after an install or an update starts
more slowly; later sessions spend a fraction of a second on the check. The hook then waits
until the plugin's server is ready (usually within 2 seconds, at most 30), so a command
typed at once finds the server's tools. If a step fails, for example on a network error,
the next session start tries again.

Claude Code starts the plugin's server while the hook runs and gives it 30 seconds to
start by default. On a first start the server waits for the hook's install, which can take
longer. Give it more time in the settings of the folder you run from
(`.claude/settings.local.json`) or in your user settings:

```json
{ "env": { "MCP_TIMEOUT": "300000" } }
```

Before the first run after an install or update, check with `/mcp` that
`plugin:certinia-i18n-explorer:explorer` is connected. If Chromium is missing anyway, the run stops
with the exact command to install it.

## Quick start

```text
/i18n-explore https://www.example.ca
```

The agent opens the site, finds how it switches between English and French, and
explores both versions: pages, menus, dialogs and forms (empty, invalid and valid input).
It reports each problem as soon as it confirms it. The run happens in a separate agent
context; your session receives only the final summary and the path to `report.md`.

`/i18n-explore-quick` takes the same arguments and runs a cheaper, faster check that
finds fewer problems. `/i18n-explore-opus-low` and `/i18n-explore-opus-medium` run on
Claude Opus; see [Presets](#presets).

The first time, Claude Code asks you to approve the plugin's tools. To skip the prompts,
add this rule to `permissions.allow` in your settings:

```text
mcp__plugin_certinia-i18n-explorer_explorer
```

To run without the interactive UI:

```bash
claude -p "/i18n-explore https://www.example.ca" --allowedTools mcp__plugin_certinia-i18n-explorer_explorer
```

## Configuration

```text
/i18n-explore <base-url> [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] [--viewport WIDTHxHEIGHT]
/i18n-explore-quick <base-url> [same options]
/i18n-explore-opus-low <base-url> [same options]
/i18n-explore-opus-medium <base-url> [same options]
```

| Option | Default | Meaning |
|---|---|---|
| `--max-tool-calls` | 120 | Browser and reporting tool calls the agent may make. |
| `--max-screenshots` | 20 | Screenshots the agent may take. |
| `--max-minutes` | 25 | Wall-clock time for the run. |
| `--output-dir` | `i18n-explorer-runs` | Where run folders are written, relative to your project folder (or absolute). |
| `--headed` | off | Opens the browser in a visible window so you can watch the run. Do not click or type in that window during the run: it can disturb the agent. Headed and headless runs use the same Chromium build and the same viewport, so their results are comparable. |
| `--viewport` | `1920x1080` | The size of the page area in CSS pixels, `WIDTHxHEIGHT`, from `320x240` to `3840x2160`, for example `--viewport 1366x768`. It changes only the window size, not the device: a small viewport is a narrow desktop browser, not a phone (no touch, no mobile user agent). Runs with different viewports are not directly comparable: layout, cut-off text and screenshots depend on it. |

The MCP server parses and enforces these options, not the model. When any limit reaches 90%,
every tool result tells the agent to wrap up. At 100%, only reporting findings and finishing
are accepted, so confirmed findings are not lost.

The model and the effort level are fixed per [preset](#presets), in the agents
(`agents/explorer.md`, `agents/explorer-quick.md`, `agents/explorer-opus-low.md`,
`agents/explorer-opus-medium.md`). They are not options. Results depend
on the model version: the same site explored with another model, or another effort level,
gives different findings. After changing the model or the effort level, run the plugin
again on a site whose problems you already know and compare the reports.

## Presets

| | Default | Quick | Opus low | Opus medium |
|---|---|---|---|---|
| Command | `/i18n-explore` | `/i18n-explore-quick` | `/i18n-explore-opus-low` | `/i18n-explore-opus-medium` |
| Model | `claude-sonnet-5-5` | `claude-sonnet-5-5` | `claude-opus-5-5` | `claude-opus-5-5` |
| Effort level | `high` | `medium` | `low` | `medium` |
| Known problems found on the sample site | 18 to 19 of 21 | 15 to 17 of 21 | 20 of 21 in every run | 21 of 21 in every run |
| Cost per run | about $0.29 | about $0.17 | about $0.55 | about $0.76 |
| Duration per run | about 2 minutes | about 1.5 minutes | about 2.5 minutes | about 3.5 minutes |

Use the default preset for a full check, and the quick preset for a fast first look. The
Opus presets found more of the known problems, but Opus uses a subscription's usage
limits faster and takes longer. All presets have the same instructions and take the same
arguments; only the model and the effort level differ. The `report.md` of a quick or an
Opus run says which preset it used.

All four presets were measured on the same day, 16 October 2026, with plugin 0.6.0: three
runs of each preset on one small sample site (five pages per language, 21 known problems)
plus one run on its bug-free version, headless, 1920×1080. The Opus low and Opus medium
runs reported no false positives. The Sonnet presets (default and quick) occasionally flag
an ISO date (YYYY-MM-DD) on a French page, which is valid in Canadian French. Every default
and quick run missed the same two problems: a button whose French label is cut off, and a
wrong `<html lang>` on one page. Every Opus medium run found both; Opus low found the button
in two of its three runs and the `<html lang>` in one. The numbers may change with model
updates, and another site will give different numbers. Cost is at API list price; nothing
is billed per run on a Claude subscription, and the figure only shows relative usage.

## Output

Each run writes a folder `<output-dir>/<YYYYMMDD-HHMMSS>-<host>[-<port>]/`:

| File | Content |
|---|---|
| `report.md` | Run metadata (plugin version, preset, model and effort level as configured and as used, browser, target and the origin the run was locked to, date, budget used, duration), a summary table by category and severity, one section per finding (EN and FR URLs, element, EN and FR text, what is wrong, suggested fix, links to evidence), and coverage per language. |
| `findings.json` | The same findings as data, in the [findings schema](docs/findings-schema.md) (version 1.4.0). |
| `trajectory.jsonl` | One line per tool call: arguments, result, page URL and language, timestamp and budget. The `start_run` line also records the browser. |
| `screenshots/` | The screenshots the agent took, named by the tool call that took them. |

All paths inside these files are relative to the run folder. `findings.json` and `report.md`
are rewritten after every finding, so a run that is interrupted keeps what it found, with
status `incomplete`.

The model and the effort level each run actually used are recorded when the agent stops:
a `SubagentStop` hook passes the agent's name, its effort level and its transcript to the
MCP server, which counts the API responses per model and per effort level. These values
are read from Claude Code's transcript, whose format can change between versions; a value
that cannot be read is shown as "not observed". The [findings schema](docs/findings-schema.md#runobserved)
describes the fields.

An example run is in [examples/sample-report](examples/sample-report/report.md).
[How it works](docs/how-it-works.md) explains the parts.

## Limitations

- **English and Canadian French only.** Other language pairs are not supported.
- **The site must link its languages** with a language switcher or `hreflang` alternates.
  The agent finds the other-language version of a page that way.
- **Language by URL only.** The browser always sends `Accept-Language: fr-CA`. Sites that
  choose the language from that header instead of the URL are not supported.
- **Origin-locked.** The agent can only open pages on the site where the start page lands,
  after redirects: `https://canada.ca` that redirects to `https://www.canada.ca` locks the
  run to `https://www.canada.ca`. A host and its `www.` form count as the same site, with the
  same scheme and port. Other subdomains (`shop.example.ca`) and other sites are refused. A
  link that redirects off the site is not followed: the browser goes back to the page it was
  on. The request to the other site is still sent; the agent does not work on that page.
- **No login.** Authenticated areas and flows that need an account are not explored.
- **The budget bounds coverage.** A large site is not covered in one run. The coverage
  section lists what the agent reached, not what it missed.
- **Findings need human review.** They come from an AI model: runs are not deterministic,
  two runs on the same site find different things, and findings can be wrong or incomplete.
  Have a person fluent in both languages review each finding before acting on it.

## Troubleshooting

| Symptom | Fix |
|---|---|
| The run stops with "Chromium is not installed" | The `SessionStart` hook could not install it, for example because of the network, or hooks are turned off. Restart Claude Code and the hook tries again, or run the command the message prints, for example `uvx --from playwright==1.56.0 playwright install --no-shell chromium`. |
| `/i18n-explore` is not found | Start Claude Code in the folder you installed the plugin for: with `--scope local` it is enabled there only. Check `/plugin` lists `certinia-i18n-explorer` as enabled. If another plugin has the same command, use `/certinia-i18n-explorer:i18n-explore`. |
| The run fails at once with "Agent 'certinia-i18n-explorer:explorer' would be spawned with zero tools" | The plugin's MCP server was not connected yet when the agent started: its Python environment was still installing, or the server was still starting. The plugin's `SessionStart` hook waits up to 30 seconds for the server; it does not help if hooks are turned off (`disableAllHooks`), if `uv` fails, or if the server takes longer. Wait until `/mcp` shows `plugin:certinia-i18n-explorer:explorer` as connected, then run the command again. If it keeps happening, let Claude Code wait longer for the server at startup: add `"MCP_CONNECT_TIMEOUT_MS": "30000"` to `env` in `~/.claude/settings.json`. |
| On Windows, after a plugin update that changes a dependency, a new session starts without the plugin's server | Another Claude Code session that uses the plugin is still open. Its server keeps the plugin's Python environment in use, so the `SessionStart` hook cannot update it (`failed to remove file …\….pyd: … being used by another process`). Close the other sessions, then restart Claude Code or reconnect the server in `/mcp`. An update from 0.5.2 or earlier can fail the same way once, on `…\i18n-explorer-mcp.exe`. A plugin installed with `--scope local` is loaded only by sessions in its folder, which makes this less likely. |
| `/mcp` shows the `plugin:certinia-i18n-explorer:explorer` server as failed | Select it in `/mcp` and reconnect; Claude Code does not reconnect a failed local server by itself. On a first start, the server may have waited for the install longer than Claude Code's 30-second start timeout: set `MCP_TIMEOUT` as shown in [Setup](#setup). If it still fails, check that `uv --version` works in the terminal Claude Code was started from, then restart Claude Code. |
| Every tool call asks for approval | Add `mcp__plugin_certinia-i18n-explorer_explorer` to `permissions.allow`, or pass it to `--allowedTools` in headless mode. |
| `navigate` answers "refused: … is not on …" | The page is on another origin than the one the start page landed on (shown in `report.md`). Start the run from a base URL on the site you want to test. |
| The report's status is `incomplete` | The agent stopped before calling `finish`, for example because of a rate limit or an interruption. The findings recorded so far are in the report. |
| `report.md` shows the model or effort level as "used: not observed" | The plugin's `SubagentStop` hook did not run (hooks turned off with `disableAllHooks`, the run was interrupted, or a Claude Code version without `mcp_tool` hooks), or the agent's transcript could not be read. The configured values are still recorded. |
| `report.md` shows an agent that "does not match" the preset | The `--preset` option was given to another command. It is set by `/i18n-explore-quick`, `/i18n-explore-opus-low` and `/i18n-explore-opus-medium`; do not pass it yourself. |
| The agent uses tools other than the plugin's | Your settings add tools to every agent (for example the `advisorModel` setting). Turn them off for the run, for example `claude -p … --settings '{"advisorModel": ""}'`. |

## Development

```bash
uv sync                  # creates .venv with the test dependencies
uv run pytest            # unit tests
claude plugin validate .
```

Versions are listed in [CHANGELOG.md](CHANGELOG.md).
