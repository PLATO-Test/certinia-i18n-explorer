# certinia-i18n-explorer

A Claude Code plugin: an agent explores Certinia PSA on a Salesforce sandbox, first in English, then in a target
language, through this plugin's MCP server (Python, Playwright). Each run writes `report.md`, `findings.json`,
`trajectory.jsonl`, `checkpoints/` and `screenshots/`. Started from i18n-explorer 0.6.2; nothing of it is left.

This repository is the plugin only. The maintainer's working folder (`..`) holds the design and decisions
(`../project/design.md`, `brainstorm.md`, `team-questions.md`) and the maintainer's own `config/run.yaml`; each
person who uses the plugin has their own working folder. User docs: `README.md`, `docs/`. How the parts fit
together, with a section for maintainers: `docs/how-it-works.md`. Most modules explain their mechanics in their
docstring: read it before changing one.

## Layout

- `.claude-plugin/`: `plugin.json`, and `marketplace.json`: the repository is its own marketplace (`source: "./"`).
- `.mcp.json` starts `launcher.py` (standard library only, run with `python -I`), which answers Claude Code at once
  from `launcher.json` and starts the real server as a child. After a change to the tools, their texts, the
  version or `mcp`, regenerate it: `uv run python -m certinia_i18n_explorer.launcher_data` (`test_launcher` compares).
  The server name `explorer` is the tools' prefix (a test checks).
- `agents/explorer.md`: the agent prompt; its `tools:`, `model:` and `effort:` are checked against the server.
  `explorer-quick.md`, `explorer-opus-low.md`, `explorer-opus-medium.md` are the same agent on another model or
  effort: a test fails unless they equal `explorer.md` except `name`, `description`, `model`, `effort`. Edit all four
  together; a new preset also goes into `options.py` and the `SubagentStop` matcher in `hooks/hooks.json`.
- `skills/i18n-explore*/`: thin entry points that fork into their preset agent. `skills/i18n-setup/`: `/i18n-setup`;
  it may run only the venv's python and `setup.py`, and names only its subcommands (a test checks).
- `hooks/`: `SessionStart` (`sync_venv.py`, standard library only): `uv sync`, Chromium after an install or update,
  then waits for this session's server (the markers of `startup.py`; a test keeps the names and the uv options in
  step with the launcher's). `SubagentStop` calls `record_agent`, which reads the model and effort actually used.
- `server/certinia_i18n_explorer/`: all logic. `session.py` (dispatch, budget, trajectory, outputs, redaction),
  `browser.py` (Playwright, org lock, settle, toasts, dialogs, grid cells), `page_js.py`, `passes.py` (the two
  passes, the cleanup of the week, the restore), `sf_rest.py` (REST: cleanup, language, login link), `sf_lang.py`,
  `sf_auth.py` (run config, logins, the language note), `sf_cli.py` (the plugin's own sf CLI in the data folder),
  `setup.py` (`/i18n-setup`), `usecases.py`, `findings.py` + `schema/`, `coverage.py`, `report_md.py`,
  `options.py` (arguments, presets), `texts/tools.yaml` (every text the agent reads).
- `tests/`: `sfdoubles.py` imitates the sf CLI and Salesforce REST; browser tests use local imitation pages.

## Environment

- Windows; Claude Code runs natively with a subscription login. There is no API key, and nothing may require one.
- Python 3.14 via uv (0.9.0 or later): `uv sync`, `uv run pytest` (`-m "not browser"` skips the Chromium tests),
  `claude plugin validate .` (its warning that `CLAUDE.md` is not loaded is expected: this file is for maintainers).
- Try the working tree with `claude --plugin-dir .`. People install from `main` through the GitHub marketplace.
- No test calls the model; whole runs are checked live on the sandbox (`../project/design.md` §1).
- In Git Bash, a bare `/i18n-explore` argument to `claude -p` is rewritten into a Windows path: set
  `MSYS_NO_PATHCONV=1` or use PowerShell.
- `.claude/settings.local.json` (gitignored) is per developer.

## Ground rules

- **The repository is public.** No real logins, org names, tokens or personal data. Fake tokens in tests must not
  have the shape of real ones (`00D<org id>!AQ...` access tokens, `5Aep861...` refresh tokens): GitHub push
  protection blocked two pushes for that. Never print or commit tokens or login links.
- **Sandbox only.** `instance_url` must be a `*.sandbox.my.salesforce.com` URL (`sf_auth.check_sandbox_url`), and
  every userinfo answer must name a sandbox domain (`sf_rest.check_sandbox_org`). Keep both checks.
- Every token of a run is redacted from every output. There is no pass-through to sf: its output holds tokens.
  A Salesforce write is never retried. Every exit of a run ends in `Session._restore_language`.
- Keep the agent and the skills thin; behaviour belongs in the server.
- `agents/explorer.md` is a measured prompt: change it only when the runtime requires it, and record why.
- Every text the agent reads is in `texts/tools.yaml`, and every one is used (tests check both).
- Keep Playwright and jsonschema out of the server's import path, so it answers before loading them. The server is
  not a console script: Windows cannot replace a running `.exe` in the shared venv.
- A test fails on the old clone-path option (`--project` followed by the plugin's folder name) anywhere in the
  package, the texts, the docs, the skills and this file.
- A change to `findings.schema.json` bumps the schema version and goes into `docs/findings-schema.md` and
  `CHANGELOG.md`.
- The version is in `pyproject.toml`, `.claude-plugin/plugin.json`, `uv.lock` and `launcher.json`, with a
  `CHANGELOG.md` entry (`test_versions_agree`; `launcher.json`: `test_launcher`). A change reaches people only with a new version: `docs/releasing.md`.
- User docs are short: they say what to do, not what general terms mean. Keep them in step with the code.
- Paths inside run outputs are relative to the run folder; use `pathlib` for all paths. No cost figures in reports.
- Run output is never edited by hand. Start every run whose output is committed or measured from a neutral folder
  outside this repository (a run started here puts this file into the explorer's context).
- All code, docs and prompts are in English.
- Back every claim that something works with a command run in the session.
