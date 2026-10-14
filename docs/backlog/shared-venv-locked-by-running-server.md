---
worth: later
added: 2026-10-14
---
# a dependency update fails on Windows while another session runs the server

All sessions share one environment (`${CLAUDE_PLUGIN_DATA}/venv`). A running server holds its
packages' `.pyd` files (for example `greenlet`, `pydantic_core`), and Windows will not replace a
file in use. So when `uv.lock` changes a dependency, the `SessionStart` hook's `uv sync` and the
server's `uv run --locked` both fail in a new session until the other sessions close; the agent then
starts with zero tools. A version bump of the plugin itself no longer fails since the server starts
with `python -m` instead of the `i18n-explorer-mcp.exe` launcher (Unreleased, after 0.5.2).

A full fix: one environment per lock hash (`${CLAUDE_PLUGIN_DATA}/venv-<lock hash prefix>`), chosen
by the hook and by `.mcp.json` alike, with old ones pruned when no process uses them. `.mcp.json`
cannot compute the hash, so the server start would need a small launcher script.

Also: the hook fails silently. When `uv sync` fails, a short reason on stderr ("another Claude Code
session is running the explorer server; close it and restart") would help. Not on stdout: that goes
into Claude's context.

Value unresolved: it depends on how often a dependency changes while several sessions are open. Pins
change rarely, and closing the other sessions once is the workaround.
