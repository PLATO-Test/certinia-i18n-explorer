# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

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
