# How it works

The plugin has three parts. The logic lives in the MCP server; the agent and the
command stay thin.

```text
/i18n-explore <url> [options]              skill: skills/i18n-explore/SKILL.md
/i18n-explore-quick <url> [options]        skill: skills/i18n-explore-quick/SKILL.md
/i18n-explore-opus-low <url> [options]     skill: skills/i18n-explore-opus-low/SKILL.md
/i18n-explore-opus-medium <url> [options]  skill: skills/i18n-explore-opus-medium/SKILL.md
        │  runs in a separate context (fork)
        ▼
explorer agent                             agents/explorer.md: claude-sonnet-5-5, effort high
                                           agents/explorer-quick.md: same, effort medium
                                           agents/explorer-opus-low.md: claude-opus-5-5, effort low
                                           agents/explorer-opus-medium.md: claude-opus-5-5, effort medium
        │  tool calls                      tools: this plugin's MCP tools only
        ▼
MCP server "explorer"                      server/certinia_i18n_explorer/, Python, started by uv
        │                                  (budget, origin lock, validation, trajectory, outputs)
        ▼
Chromium (Playwright), headless or headed  ──►  the website
```

## 1. The command

`/i18n-explore` is a skill with `context: fork`. Claude Code runs it inside the `explorer`
agent, in its own context. Your session does not see the browsing, only the agent's final
message: the run status, the number of findings by severity, and the path to `report.md`.

`/i18n-explore-quick` is the same skill for the quick preset. It runs the `explorer-quick`
agent and passes `--preset quick` to `start_run` in front of your arguments, so the run's
outputs record the preset. `/i18n-explore-opus-low` and `/i18n-explore-opus-medium` do the
same for the two Opus presets, with the `explorer-opus-low` and `explorer-opus-medium`
agents. The server's preset table (`server/certinia_i18n_explorer/options.py`) lists each preset's
agent, model and effort level.

## 2. The agent

The agent is a QA tester for Canadian French. It has no site map and no list of known
problems. It finds the site's two languages through the language switcher or `hreflang`
links. For each page and state it reaches in French, it compares the English counterpart
in the same state. It opens menus and dialogs and submits every form both empty or invalid
and with plausible input. It reports each problem once, as soon as it has confirmed it.

The agent can use only the plugin's tools. It has no access to files, the shell or the web
outside the browser.

The four agents, `explorer`, `explorer-quick`, `explorer-opus-low` and
`explorer-opus-medium`, have the same instructions, the same tools and the same turn limit;
only the model and the effort level differ. A test fails if they drift apart.

## 3. The MCP server

Claude Code starts the server with `uv run … python -P -m certinia_i18n_explorer`, from the plugin
folder, in a Python environment in the plugin's data folder. All sessions share that
environment. `python -m` instead of a console-script launcher (`Scripts\*.exe`): Windows
cannot replace a running `.exe`, so a version bump could not be installed while another
session runs the server. A `SessionStart` hook (`hooks/`) creates or
updates that environment with `uv sync` before the first prompt. Claude Code starts the
server while the hook runs; the server's `uv run` waits for the hook's sync, then starts.
Without the hook, a new or outdated environment could still be installing when
`/i18n-explore` starts the agent, and the agent would start without its tools. After an
install or update, the hook also installs the Chromium build of the locked Playwright
version, compiles the environment's bytecode and imports the server once, so later server
starts are short. Then the hook waits, up to 30 seconds, until the session's server has
answered its first `tools/list` (the server writes a marker file in the plugin's data
folder): the agent gets only the tools of the servers connected when the prompt goes
through, and Claude Code's own wait for the server ends after 5 seconds. The server loads
Playwright and jsonschema only when a run starts, so it answers sooner. The tools:

| Tool | What it does |
|---|---|
| `start_run` | Parses the command's arguments, opens the browser at the base URL, sets the origin lock from the page it lands on, and returns the budget. |
| `navigate`, `click`, `fill`, `select`, `press` | Drive the page. Elements are addressed by `data-testid`, or by ARIA role and accessible name. |
| `read_page` | The visible page as an accessibility-style tree, including open dialogs. |
| `screenshot` | The viewport or the full page, as evidence. |
| `inspect` | An element's size, overflow and attributes, to confirm cut-off text. |
| `page_info` | The declared language, the `hreflang` alternates and the URL. |
| `report_finding` | Validates a finding against the [schema](findings-schema.md) and records it. |
| `finish` | Ends the run with the agent's summary. |
| `record_agent` | Not for the agents. Called by the plugin's `SubagentStop` hook when the agent stops; records the model and effort level the agent used (see below). |

The server, not the agent, enforces the rules:

- **Budget.** It counts tool calls, screenshots and minutes. Every result ends with the
  budget used. From 90% of any limit the result also says to wrap up. At 100%, only
  `report_finding` and `finish` are accepted.
- **Origin lock.** `start_run` sets the lock from the URL the start page lands on after
  redirects, not from the URL as typed: `https://canada.ca` that lands on
  `https://www.canada.ca` locks the run to `https://www.canada.ca`. If the start page
  redirects to another site entirely, the lock follows the landing page; if it fails to
  load, the lock is the typed origin. `report.md` and `findings.json` record both origins.
  A host and its `www.` form are the same site, with the same scheme and port; other
  subdomains are not, and `localhost` and `127.0.0.1` are different hosts. Default ports
  are ignored (`https://example.ca:443` is `https://example.ca`).
  A `navigate` to another site is refused. A navigation started by script to another site
  is answered with 204 No Content, and the browser stays where it was. When a navigation
  that was allowed (`navigate`, `click`, `press`, or a new tab) redirects off the site, the
  browser goes back to the page it was on, the URL is recorded as a blocked navigation, and
  the agent is told that the page redirected off the site. The request to the other site
  is still sent; the agent never works on that page.
- **Validation.** A finding with invalid or missing fields is refused, with every error listed.
- **Trajectory.** Every call, with its arguments, result, page URL and page language, is
  appended to `trajectory.jsonl`.

The browser is always the same full Chromium build: headless, or in a visible window with
`--headed`. The viewport is 1920×1080 unless `--viewport` sets it, the timezone is
America/Toronto, and the `Accept-Language` is `fr-CA`.

## Outputs and coverage

After every recorded finding and at `finish`, the server rewrites `findings.json` and
`report.md`. They record the preset, the configured model and effort level, and the
browser (version, headless or headed, viewport) from the start. When the agent stops, a `SubagentStop` hook (`hooks/hooks.json`, type `mcp_tool`)
calls `record_agent` with the agent's name, its effort level and the path of its
transcript. The server counts the API responses per model and per effort level in that
transcript, checks that the transcript belongs to the current run, and rewrites both
files. The server cannot see the model it serves, so this is the only source of the
values actually used. The transcript format is internal to Claude Code; a value that
cannot be read is recorded as null and shown as "not observed".

Coverage in the report comes from the trajectory. It lists, per declared page
language, the pages reached, the dialogs opened and the forms submitted (empty, partial or
filled). There is no site map, so it cannot list what was missed.
