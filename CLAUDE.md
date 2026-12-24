# certinia-i18n-explorer

A Claude Code plugin: an agent explores Certinia PSA on a Salesforce sandbox through this plugin's MCP server
(Python, Playwright); with `--lang`, first in English, then in the target language. Each run writes `report.md`,
`findings.json`, `trajectory.jsonl`, `screenshots/` and, once a checkpoint is taken, `checkpoints/`.
`.claude-plugin/marketplace.json` makes the repository its own marketplace (`source: "./"`).

This repository is the plugin only. The maintainer's working folder (`..`) holds the design and decisions
(`../project/design.md`, `brainstorm.md`, `team-questions.md`) and the maintainer's own `config/run.yaml`; each
person who uses the plugin has their own working folder. User docs: `README.md`, `docs/`. How the parts fit
together, with a section for maintainers: `docs/how-it-works.md`. All logic is in `server/certinia_i18n_explorer/`;
each module's docstring explains it: read it before changing the module.

## Files that change together

Tests check most of these; keep them in step by hand where they do not.

- A change to the tools, their texts, the version or `mcp`: regenerate `launcher.json` (the launcher's answers while
  the server starts): `uv run python -m certinia_i18n_explorer.launcher_data`.
- The four agents (`agents/explorer*.md`) are one agent on another model or effort: they differ only in `name`,
  `description`, `model` and `effort`; edit them together. Their `tools:` are the server's tools except `record_agent` (the hook's), and their `name`,
  `model` and `effort` are their entry in `PRESETS` (`options.py`).
- A new preset: its agent, its skill (`skills/i18n-explore-<name>/`), `PRESETS`, `SKILLS` in
  `tests/test_plugin_config.py`, the `SubagentStop` matcher in `hooks/hooks.json`, and the `preset` enum in
  `findings.schema.json` (a schema change: see the ground rules).
- `skills/i18n-setup/` may run only the venv's python with `setup.py`, and names only its subcommands.
- `hooks/sync_venv.py` uses the launcher's uv options and Python, and the startup marker names of `startup.py`.
- `hooks/progress.tsx` (the band above the prompt) names the server's tools and reads the words of seven results in
  `texts/tools.yaml`; its usual run time is also in `docs/getting-started.md`.
- uv's Python and Chromium live in the data folder (Claude Desktop, an MSIX package, redirects `AppData`): the
  folder names in `hooks/hooks.json` (the PowerShell line), `.mcp.json` `env`, `sync_venv.tool_folders` and
  `setup.BROWSERS_DIR` agree.
- The `.mcp.json` server name `explorer` is part of the tool prefix in the agents:
  `mcp__plugin_certinia-i18n-explorer_explorer__`.

## Environment

- Windows; Claude Code runs natively with a subscription login. There is no API key, and nothing may require one.
- Python 3.14 via uv (0.9.0 or later): `uv sync`, `uv run pytest` (`-m "not browser"` skips the Chromium tests),
  `uv run ruff check .` (the rules: `pyproject.toml`),
  `claude plugin test .` (the band, `tests/progress.test.tsx`), `claude plugin validate .` (its warning
  that `CLAUDE.md` is not loaded is expected: this file is for maintainers).
- Try the working tree from a separate working folder with `claude --plugin-dir <this repository>` (`/i18n-setup`
  refuses the plugin's own folder). People install from `main` through the GitHub marketplace.
- No test calls the model; whole runs are checked live on the sandbox (`../project/design.md` §1).
- In Git Bash, a bare `/i18n-explore` argument to `claude -p` is rewritten into a Windows path: set
  `MSYS_NO_PATHCONV=1` or use PowerShell.
- `.claude/settings.local.json` (gitignored) is per developer.

## Ground rules

- **The repository is public.** No real logins, org names, tokens or personal data. Fake tokens in tests must not
  have the shape of real ones (`00D<org id>!AQ...` access tokens, `5Aep861...` refresh tokens): GitHub push
  protection rejects a push that contains them. Never print or commit tokens or login links.
- **Sandbox only.** `instance_url` must be a `*.sandbox.my.salesforce.com` URL (`sf_auth.check_sandbox_url`), and
  every userinfo answer must name a sandbox domain (`sf_rest.check_sandbox_org`). Keep both checks.
- Every token of a run is redacted from every text output (screenshots cannot be). There is no pass-through to
  sf: its output holds tokens. A Salesforce write is never retried after a network error (it may have been
  applied); a 401 means it was not, so it is repeated once with a new token. Every exit of a run ends in
  `Session._restore_language`.
- Keep the agent and the skills thin; behaviour belongs in the server.
- `agents/explorer.md` is a measured prompt: change it only when the runtime requires it, and record why.
- Every text the agent reads belongs in `texts/tools.yaml` (tests check that each message used exists and each
  one is used, not that no text is written inline).
- Keep Playwright and jsonschema out of the server's import path, so it answers before loading them. The server is
  not a console script: Windows cannot replace a running `.exe` in the shared venv.
- A test fails on the old clone-path option (`--project` followed by the plugin's folder name) in the package's
  Python and YAML, the Markdown of the root, `docs/`, `skills/` and `agents/`, and `examples/` (not in
  `CHANGELOG.md`).
- A change to `findings.schema.json` bumps the schema version and goes into `docs/findings-schema.md` and
  `CHANGELOG.md`.
- People install from `main`, and Claude Code keeps a plugin by its version, so a change reaches them only with a
  new version: a patch for fixes and docs, a minor for new behaviour. A release: the version in `pyproject.toml`
  and `.claude-plugin/plugin.json`; `uv lock` (the server starts with `uv run --locked`, a stale lock stops it);
  `uv run python -m certinia_i18n_explorer.launcher_data`; a `## [X.Y.Z] - YYYY-MM-DD` entry at the top of
  `CHANGELOG.md`; `uv run pytest`, `uv run ruff check .`, `claude plugin test .` and `claude plugin validate .` pass; commit on
  `main`, `git tag vX.Y.Z`, `git push origin main vX.Y.Z`.
- User docs are short: they say what to do, not what general terms mean. Keep them in step with the code.
- Paths inside run outputs are relative to the run folder; use `pathlib` for all paths. No cost figures in reports.
- Run output is never edited by hand. Start every run whose output is committed or measured from a neutral folder
  outside this repository (a run started here puts this file into the explorer's context).
- All code, docs and prompts are in English.
- Back every claim that something works with a command run in the session.
