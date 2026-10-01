"""The plugin's files and the server agree with each other."""

import importlib.util
import json
import re
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

from i18n_explorer.server import MODEL_CONFIGURED, Explorer

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "mcp__plugin_i18n-explorer_explorer__"


def frontmatter(path: Path) -> dict[str, str]:
    head = path.read_text(encoding="utf-8").split("---\n")[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines())


def test_agent_tools_are_exactly_the_server_tools():
    agent = frontmatter(ROOT / "agents" / "explorer.md")
    listed = [t.strip() for t in agent["tools"].split(",")]
    assert listed == [PREFIX + t.name for t in Explorer().tools()]


def test_agent_model_matches_the_model_in_reports():
    assert frontmatter(ROOT / "agents" / "explorer.md")["model"] == MODEL_CONFIGURED == "claude-sonnet-5-5"


def test_agent_runs_at_high_effort():
    assert frontmatter(ROOT / "agents" / "explorer.md")["effort"] == "high"


def test_skill_forks_into_the_agent():
    skill = frontmatter(ROOT / "skills" / "i18n-explore" / "SKILL.md")
    assert skill["context"] == "fork"
    assert skill["agent"] == "i18n-explorer:explorer"
    assert skill["disable-model-invocation"] == "true"


def test_versions_agree():
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert plugin["version"] == project["version"] == version("i18n-explorer")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## \[{re.escape(plugin['version'])}\]", changelog, re.MULTILINE)


def test_mcp_server_name_matches_the_tool_prefix():
    config = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    assert list(config["mcpServers"]) == ["explorer"]


def test_session_start_hook_syncs_the_servers_environment(monkeypatch):
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    (entry,) = hooks["SessionStart"]
    assert set(entry["matcher"].split("|")) == {"startup", "resume"}
    (hook,) = entry["hooks"]
    assert [hook["command"], *hook["args"]] == ["uv", "run", "--quiet", "--no-project",
                                                "${CLAUDE_PLUGIN_ROOT}/hooks/sync_venv.py"]

    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # hooks/ ships with the plugin
    spec = importlib.util.spec_from_file_location("sync_venv", ROOT / "hooks" / "sync_venv.py")
    sync_venv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync_venv)
    server = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["explorer"]
    # same project options as the server's `uv run`, and the same environment
    assert server["args"][0] == "run" and server["args"][-1] == "i18n-explorer-mcp"
    assert sync_venv.command("${CLAUDE_PLUGIN_ROOT}") == ["uv", "sync", *server["args"][1:-1]]
    assert sync_venv.environment("${CLAUDE_PLUGIN_DATA}") == str(Path(server["env"]["UV_PROJECT_ENVIRONMENT"]))
