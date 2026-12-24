"""The plugin's files and the server agree with each other."""

import ast
import importlib.util
import json
import re
import string
import tomllib
from importlib.metadata import version
from pathlib import Path

from certinia_i18n_explorer.findings import load_schema
from certinia_i18n_explorer.options import FLAGS, PRESETS, Preset
from certinia_i18n_explorer.server import RECORD_AGENT, RECORD_SCHEMA, Explorer
from certinia_i18n_explorer.setup import build_parser
from certinia_i18n_explorer.texts import load_texts
from helpers import ROOT

PREFIX = "mcp__plugin_certinia-i18n-explorer_explorer__"
SKILLS = {"default": ROOT / "skills" / "i18n-explore" / "SKILL.md",
          "sonnet-high": ROOT / "skills" / "i18n-explore-sonnet-high" / "SKILL.md",
          "opus-low": ROOT / "skills" / "i18n-explore-opus-low" / "SKILL.md",
          "opus-medium": ROOT / "skills" / "i18n-explore-opus-medium" / "SKILL.md"}
# the only frontmatter keys in which the agents of the presets may differ
PER_PRESET = ("name", "description", "model", "effort")


def frontmatter(path: Path) -> dict[str, str]:
    head = path.read_text(encoding="utf-8").split("---\n")[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines())


def body(path: Path) -> str:
    return path.read_text(encoding="utf-8").split("---\n", 2)[2]


def agent_file(preset: Preset) -> Path:
    return ROOT / "agents" / f"{preset.agent}.md"


def test_agent_tools_are_exactly_the_server_tools():
    for preset in PRESETS.values():
        listed = [t.strip() for t in frontmatter(agent_file(preset))["tools"].split(",")]
        assert listed == [PREFIX + t.name for t in Explorer().tools() if t.name != RECORD_AGENT]


def test_agents_match_their_presets():
    for preset in PRESETS.values():
        agent = frontmatter(agent_file(preset))
        assert (agent["name"], agent["model"], agent["effort"]) == (preset.agent, preset.model, preset.effort)


def test_every_preset_agent_is_the_default_agent_with_another_model_or_effort():
    default = agent_file(PRESETS["default"])
    same = lambda fm: {k: v for k, v in fm.items() if k not in PER_PRESET}  # noqa: E731
    assert {"tools", "maxTurns"} <= set(same(frontmatter(default)))
    for name, preset in PRESETS.items():
        agent = agent_file(preset)
        assert body(agent) == body(default), name
        assert set(frontmatter(agent)) == set(frontmatter(default)), name
        assert same(frontmatter(agent)) == same(frontmatter(default)), name
    assert len({agent_file(p) for p in PRESETS.values()}) == len(PRESETS)


def test_skills_fork_into_their_preset_agents():
    for name, path in SKILLS.items():
        skill = frontmatter(path)
        assert skill["context"] == "fork"
        assert skill["agent"] == f"certinia-i18n-explorer:{PRESETS[name].agent}"
        assert skill["disable-model-invocation"] == "true"
        assert skill["argument-hint"] == frontmatter(SKILLS["default"])["argument-hint"]
    assert set(SKILLS) == set(PRESETS)
    assert body(SKILLS["default"]) == "Arguments for start_run: $ARGUMENTS\n"
    for name in set(PRESETS) - {"default"}:
        assert body(SKILLS[name]) == f"Arguments for start_run: --preset {name} $ARGUMENTS\n"


def test_the_setup_skill_runs_only_the_setup_module():
    path = ROOT / "skills" / "i18n-setup" / "SKILL.md"
    skill, text = frontmatter(path), body(path)
    assert skill["name"] == "i18n-setup" and skill["disable-model-invocation"] == "true"
    assert "context" not in skill  # it runs in the session: the person answers its questions
    module = "certinia_i18n_explorer.setup"
    assert importlib.util.find_spec(module) is not None
    assert skill["allowed-tools"] == 'Bash("${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -P -m ' + module + " *)"
    assert f"-P -m {module} --project-dir \"${{CLAUDE_PROJECT_DIR}}\" --data-dir \"${{CLAUDE_PLUGIN_DATA}}\"" in text
    commands = set(build_parser()._subparsers._group_actions[0].choices)
    named = set(re.findall(r"`SETUP ([a-z][a-z-]+)", text))
    named |= set(re.findall(r"`(config|install|settings|login|language|clear-auth-cache)\b", text))
    assert named and named <= commands and {"doctor", "config", "install", "login", "logout"} <= named
    for flag in re.findall(r"(?<![\w-])--[a-z][a-z-]*", text):
        assert flag in {"--project-dir", "--data-dir", "--instance-url", "--staff", "--manager", "--replace", "--role",
                        "--usecase", "--lang"}, flag
    assert not re.search(r"\bsf (org|data|alias|login|logout)\b", text)
    assert "$CLAUDE_PLUGIN_DATA" not in text.replace("${CLAUDE_PLUGIN_DATA}", "")
    assert len(text.splitlines()) < 40  # thin: every decision is in Python


def test_no_fix_text_or_doc_names_the_old_clone_path():
    """`--project certinia-i18n-explorer` was the path of a clone beside the working folder; there is none now."""
    old = "--project " + "certinia-i18n-explorer"
    files = [*SERVER.rglob("*.py"), *SERVER.rglob("*.yaml"), *ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"),
             *(ROOT / "skills").rglob("*.md"), *(ROOT / "agents").glob("*.md"),
             *(f for f in (ROOT / "examples").rglob("*") if f.is_file())]
    assert len(files) > 20
    assert [str(f) for f in files if old in f.read_text(encoding="utf-8") and f.name != "CHANGELOG.md"] == []


def test_versions_agree():
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert plugin["version"] == project["version"] == version("certinia-i18n-explorer")
    # the server starts with `uv run --locked`: a lock that still names the old version stops it
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]
    assert [p["version"] for p in lock if p["name"] == "certinia-i18n-explorer"] == [plugin["version"]]
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## \[{re.escape(plugin['version'])}\]", changelog, re.MULTILINE)


def test_mcp_server_name_matches_the_tool_prefix():
    config = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    assert list(config["mcpServers"]) == ["explorer"]


def test_subagent_stop_hook_records_the_agent():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    (entry,) = hooks["SubagentStop"]
    for preset in PRESETS.values():
        assert re.search(entry["matcher"], f"certinia-i18n-explorer:{preset.agent}")
    for other in ("", "Explore", "certinia-i18n-explorer:other", "certinia-i18n-explorer:explorer-sonnet-high-2",
                  "certinia-i18n-explorer:explorer-quick", "certinia-i18n-explorer:explorer-sonnet",
                  "certinia-i18n-explorer:explorer-opus", "certinia-i18n-explorer:explorer-opus-high",
                  "certinia-i18n-explorer:explorer-opus-low-2"):
        assert not re.search(entry["matcher"], other)
    (hook,) = entry["hooks"]
    (server,) = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    assert (hook["type"], hook["server"], hook["tool"]) == ("mcp_tool", f"plugin:certinia-i18n-explorer:{server}", RECORD_AGENT)
    assert RECORD_AGENT in [t.name for t in Explorer().tools()]
    assert set(hook["input"]) == set(RECORD_SCHEMA["properties"])


SERVER = ROOT / "server" / "certinia_i18n_explorer"
BAND = ROOT / "hooks" / "progress.tsx"


def test_the_band_watches_the_server_tools():
    text = BAND.read_text(encoding="utf-8")
    assert json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["modules"] == [f"./{BAND.name}"]
    assert f"const TOOL = /^{PREFIX}/" in text
    doing = re.search(r"const DOING.*?= \{\n(.*?)\n\}", text, re.DOTALL)[1]
    # start_run and next_pass have a line of their own; record_agent is the hook's, after the run
    assert set(re.findall(r"^  (\w+): '", doing, re.MULTILINE)) == {t.name for t in Explorer().tools()} - {
        "start_run", "next_pass", RECORD_AGENT}


def test_the_band_reads_the_results_as_the_server_words_them():
    """What the band counts (hooks/progress.tsx, RESULTS) matches the message of that name and no refusal."""
    match = re.search(r"const[ \t]+RESULTS[ \t]*=[ \t]*\{[ \t]*\n(.*?)\n[ \t]*\}",
                      BAND.read_text(encoding="utf-8"), re.DOTALL)
    assert match, "hooks/progress.tsx: could not find the RESULTS block"
    block = match[1]
    patterns = dict(re.findall(r"^[ \t]*(\w+)[ \t]*:[ \t]*/(.+)/[ \t]*,[ \t]*(?://.*)?$", block, re.MULTILINE))
    assert set(patterns) == {"run_started", "run_not_started", "no_run", "pass_2_started", "checkpoint_saved", "recorded",
                             "finish_result"}
    messages = load_texts().messages
    values = {name: "1" for text in messages.values() if isinstance(text, str)
              for _, name, _, _ in string.Formatter().parse(text) if name} | {"lang": "fr:fr_CA", "name": "a.b-c_1"}
    for key, pattern in patterns.items():
        assert re.match(pattern, messages[key].format(**values)), key
        others = {k for k in messages if isinstance(messages[k], str) and k != key
                  and re.match(pattern, messages[k].format(**values))}
        assert others <= ({"finished"} if key == "finish_result" else set()), key
    assert re.match(patterns["pass_2_started"], messages["pass_2_started"].format(**values))[1] == "fr:fr_CA"


def test_the_band_and_the_docs_give_the_same_usual_time():
    low, high = re.search(r"'a run usually takes (\d+)-(\d+) min'", BAND.read_text(encoding="utf-8")).groups()
    assert f"about {low} to {high} minutes" in (ROOT / "docs" / "getting-started.md").read_text(encoding="utf-8")


def _constants(node: ast.AST) -> list[str] | None:
    """The string constants an expression can be: a constant, or a (nested) conditional of constants."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        body, orelse = _constants(node.body), _constants(node.orelse)
        return body + orelse if body is not None and orelse is not None else None
    return None


def _keywords(call: ast.Call, module: ast.Module, func: ast.FunctionDef) -> set[str] | None:
    """The keyword names a call passes; `**self.helper(...)` is resolved through the dict the helper returns.
    None if a `**` cannot be resolved."""
    names: set[str] = set()
    for kw in call.keywords:
        if kw.arg is not None:
            names.add(kw.arg)
        elif (isinstance(kw.value, ast.Call) and isinstance(kw.value.func, ast.Attribute)
              and (helper := _function(module, kw.value.func.attr)) is not None):
            returned = [n.value for n in ast.walk(helper) if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict)]
            if len(returned) != 1:
                return None
            names |= {k.value for k in returned[0].keys}
        elif isinstance(kw.value, ast.Name) and func.args.kwarg and kw.value.id == func.args.kwarg.arg:
            continue  # the caller's own keywords: added by _msg_uses for each caller
        else:
            return None
    return names


def _function(module: ast.Module, name: str) -> ast.FunctionDef | None:
    return next((n for n in ast.walk(module) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == name), None)


def _msg_uses() -> list[tuple[str, str, set[str]]]:
    """(where, key, keyword names) for every `<texts>.msg(...)` call in the server. A key held in a variable is
    resolved through its assignments in the function, or through the calls of the function that pass it."""
    uses, unresolved = [], []
    for path in sorted(SERVER.glob("*.py")):
        module = ast.parse(path.read_text(encoding="utf-8"))
        for func in [n for n in ast.walk(module) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            for call in [n for n in ast.walk(func) if isinstance(n, ast.Call)]:
                if not (isinstance(call.func, ast.Attribute) and call.func.attr == "msg" and call.args):
                    continue
                where = f"{path.name}:{call.lineno}"
                keywords = _keywords(call, module, func)
                first = call.args[0]
                keys = _constants(first)
                if keys is not None and keywords is not None:
                    uses += [(where, key, keywords) for key in keys]
                    continue
                if isinstance(first, ast.Name) and keywords is not None:
                    assigned = [_constants(n.value) for n in ast.walk(func) if isinstance(n, ast.Assign)
                                and any(isinstance(t, ast.Name) and t.id == first.id for t in n.targets)]
                    if assigned and all(a is not None for a in assigned):
                        uses += [(where, key, keywords) for a in assigned for key in a]
                        continue
                    params = [a.arg for a in func.args.args]
                    if first.id in params:  # a template passed in by the callers: self.<func>("key", ..., kw=...)
                        position = params.index(first.id) - 1  # after self
                        callers = [c for c in ast.walk(module) if isinstance(c, ast.Call)
                                   and isinstance(c.func, ast.Attribute) and c.func.attr == func.name]
                        found = [(_constants(c.args[position]), {k.arg for k in c.keywords if k.arg}) for c in callers
                                 if len(c.args) > position]
                        if found and all(keys is not None for keys, _ in found):
                            uses += [(where, key, keywords | extra) for keys, extra in found for key in keys]
                            continue
                unresolved.append(where)
    assert not unresolved, f"msg() calls this test cannot resolve: {unresolved}"
    return uses


def test_every_message_the_server_uses_exists_and_formats():
    messages = load_texts().messages
    uses = _msg_uses()
    assert len(uses) > 50  # the scan found the calls
    for where, key, keywords in uses:
        assert key in messages, f"{where}: no message {key!r} in texts/tools.yaml"
        fields = {name.split(".")[0].split("[")[0] for _, name, _, _ in string.Formatter().parse(messages[key]) if name}
        assert fields <= keywords, f"{where}: {key!r} needs {sorted(fields - keywords)}, the call gives {sorted(keywords)}"


def test_every_message_in_the_texts_is_used():
    used = {key for _, key, _ in _msg_uses()}
    looked_up = set()  # read as texts.messages["..."] rather than through msg()
    for path in SERVER.glob("*.py"):
        looked_up |= set(re.findall(r'messages\["([a-z_]+)"\]', path.read_text(encoding="utf-8")))
        looked_up |= set(re.findall(r'\bm\["([a-z_]+)"\]', path.read_text(encoding="utf-8")))
    assert set(load_texts().messages) - used - looked_up == set()


def test_the_agent_prompt_and_the_tool_texts_name_only_what_the_server_has():
    """A tool or its argument, a finding field or category, or an option the agent reads about must exist (a leftover --charter
    or a removed tool would send the agent after something that is gone)."""
    schema = load_schema()["$defs"]["finding"]
    tools = Explorer().tools()
    known = ({t.name for t in tools} | {a for t in tools for a in t.input_schema["properties"]} | set(schema["properties"])
             | set(schema["properties"]["category"]["enum"]))
    prompt = body(agent_file(PRESETS["default"]))
    names = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", prompt))
    assert names - known == set(), "agents/explorer.md names what the server does not have"
    tools_yaml = (SERVER / "texts" / "tools.yaml").read_text(encoding="utf-8")
    for text in (prompt, tools_yaml):
        assert set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", text)) <= set(FLAGS)
