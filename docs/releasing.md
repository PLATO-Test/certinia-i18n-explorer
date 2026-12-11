# Releasing (maintainers)

People install the plugin from this repository's `main` branch (it is its own marketplace). `main` is what they
get: work in progress stays on a branch until it is released.

1. Pick the version: a patch (`0.18.1`) for fixes and docs, a minor (`0.19.0`) for new behaviour.
2. Set it in `pyproject.toml` and `.claude-plugin/plugin.json`, then run `uv lock`. `uv.lock` records the version too,
   and the server starts with `uv run --locked`: with a stale lock it does not start at all. Then
   `uv run python -m certinia_i18n_explorer.launcher_data`: `launcher.json` holds the server's version too (the
   launcher's answers while the server starts).
3. Add a `## [X.Y.Z] - YYYY-MM-DD` entry at the top of `CHANGELOG.md`.
4. `uv run pytest` and `claude plugin validate .` pass (`test_versions_agree` checks steps 2 and 3).
5. Commit on `main`, tag it and push both:

   ```powershell
   git tag vX.Y.Z
   git push origin main vX.Y.Z
   ```

Claude Code installs a plugin into a folder named by the version in `plugin.json`, so every change on `main`
needs a new version: without one, `claude plugin update` keeps the old copy.

People update as `docs/getting-started.md` ("Update and uninstall") says: close every Claude Code session, then
`claude plugin marketplace update` and `claude plugin update`. The first session after an update runs the
`SessionStart` hook again (`uv sync`, and Chromium if Playwright changed).
