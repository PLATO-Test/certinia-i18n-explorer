# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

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
