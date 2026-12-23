"""The MCP server behind the plugin (stdio).

Built on the SDK's low-level server on purpose: it passes tool arguments through
without validating them against the input schema, so every call, valid or not, is
counted, recorded in the trajectory, and report_finding answers with its own
field-level errors.

One server process lives as long as the Claude Code session. start_run opens a run
(closing any earlier one); every other tool acts on the current run.
"""

import asyncio
import dataclasses
import os
import re
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import observe, options, sf_auth, sf_rest, startup, usecases
from .browser import BrowserSession, Org, SetupError
from .findings import load_schema
from .passes import Passes
from .session import TOOL_NAMES, RunInfo, Session, input_schemas
from .texts import Texts, load_texts

SERVER_NAME = "explorer"
DISTRIBUTION = "certinia-i18n-explorer"
START_SCHEMA = {"type": "object", "properties": {"arguments": {"type": "string"}}, "required": ["arguments"]}
# Called by the SubagentStop hook in hooks/hooks.json, not by the agents (see observe.py).
RECORD_AGENT = "record_agent"
RECORD_SCHEMA = {"type": "object", "properties": {"agent_type": {"type": "string"},
                                                  "agent_transcript_path": {"type": "string"},
                                                  "effort_level": {"type": "string"}}}


def project_dir() -> Path:
    """The user's project folder, passed in by .mcp.json; the working directory otherwise."""
    return Path(os.environ.get("I18N_EXPLORER_PROJECT_DIR") or os.getcwd())


def run_id_for(base_url: str, when: datetime) -> str:
    parts = urlsplit(base_url)
    host = parts.hostname or "site"
    name = f"{host}-{parts.port}" if parts.port else host
    return f"{when:%Y%m%d-%H%M%S}-{re.sub(r'[^A-Za-z0-9.-]', '_', name)}"


def run_folder(output_dir: str, run_id: str, base: Path) -> tuple[Path, str]:
    """The run folder, and how to show it: relative to the project folder when inside it."""
    root = Path(output_dir)
    root = root if root.is_absolute() else base / root
    folder = root / run_id
    suffix = 2
    while folder.exists():
        folder = root / f"{run_id}-{suffix}"
        suffix += 1
    try:
        shown = folder.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        shown = folder.resolve().as_posix()
    return folder, shown


@dataclasses.dataclass(frozen=True)
class SalesforceRun:
    """What a Salesforce run is made of: the base URL, the org lock, the opener (a fresh frontdoor URL for the
    run role), the run's one REST connector and the roles whose tokens are fetched at the start."""
    base_url: str
    org: Org
    opener: Any
    connector: sf_rest.Connector | None = None
    prefetch_roles: tuple[sf_auth.Role, ...] = ()
    role: sf_auth.Role | None = None
    roles: tuple[sf_auth.Role, ...] = ()


def salesforce(opts: options.RunOptions) -> SalesforceRun:
    """A Salesforce run from the run config (loaded once). The base URL is the instance URL plus the home
    page. The opener asks the REST API for a fresh frontdoor URL; the tokens come from the sf CLI, once per
    role (with --lang the other roles of the config are prefetched too: the manager rejects a Submitted timecard)."""
    instance_url, sf_command, roles = sf_auth.load_config(sf_auth.default_config())
    role = next((r for r in roles if r.name == opts.role), None)
    if role is None:
        raise options.OptionsError(usecases.role_not_in_config(usecases.folder() / f"{opts.usecase.id}{usecases.SUFFIX}",
                                                               opts.role, [r.name for r in roles]))
    org = Org.from_instance_url(instance_url)
    connector = sf_rest.Connector(instance_url, sf_rest.cli_token(sf_auth.make_runner(sf_command), instance_url))
    prefetch = (role, *(r for r in roles if r is not role)) if opts.lang is not None else (role,)
    base_url = instance_url.rstrip("/") + options.HOME
    return SalesforceRun(base_url, org, lambda: connector(role).frontdoor(options.HOME), connector, prefetch,
                         role, tuple(roles))


def passes_for(opts: options.RunOptions, sf: SalesforceRun) -> Passes | None:
    """The two passes of a run with --lang (None without it): REST clients per role from the run's connector."""
    if opts.lang is None:
        return None
    return Passes(sf.role, sf.connector, opts.lang, roles=list(sf.roles))


def _content(block: dict[str, Any]) -> types.TextContent | types.ImageContent:
    if block["type"] == "image":
        return types.ImageContent(type="image", data=block["data"], mimeType=block["mimeType"])
    return types.TextContent(type="text", text=block["text"])


def _result(text: str, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], isError=is_error)


class Explorer:
    """The server's state: the texts, the schema and the current run."""

    def __init__(self, texts: Texts | None = None) -> None:
        self.texts = texts or load_texts()
        self.schema = load_schema()
        self.session: Session | None = None
        self.unrestored: str | None = None  # a run's language could not be put back: say so, do not stack runs
        self.unrestored_run: Passes | None = None  # the passes of that run
        self.unrestored_note: Path | None = None  # its language note, if there was one when the restore failed
        self._start_lock = asyncio.Lock()

    def tools(self) -> list[types.Tool]:
        schemas = input_schemas(self.schema)
        tools = [types.Tool(name="start_run", description=self.texts.tools["start_run"], inputSchema=START_SCHEMA)]
        tools += [types.Tool(name=n, description=self.texts.tools[n], inputSchema=schemas[n]) for n in TOOL_NAMES]
        tools.append(types.Tool(name=RECORD_AGENT, description=self.texts.tools[RECORD_AGENT],
                                inputSchema=RECORD_SCHEMA))
        return tools

    async def start_run(self, arguments: str) -> types.CallToolResult:
        async with self._start_lock:
            try:
                opts = options.parse(arguments)
            except options.OptionsError as exc:
                return _result(self.texts.msg("run_not_started", message=sf_auth.mask_tokens(str(exc)), usage=options.USAGE), True)
            try:
                sf = salesforce(opts)
                passes = passes_for(opts, sf)
            except (options.OptionsError, sf_auth.ConfigError, ValueError) as exc:
                return _result(self.texts.msg("run_not_started", message=sf_auth.mask_tokens(str(exc)), usage=options.USAGE), True)
            opts = dataclasses.replace(opts, base_url=sf.base_url)
            await self.close()
            if self.unrestored and self._note_is_gone():
                self.unrestored = None
            if opts.lang is not None and self.unrestored:
                return _result(self.texts.msg("run_not_started", message=self.unrestored, usage=options.USAGE), True)
            base = project_dir()
            started = datetime.now().astimezone()
            run_id = run_id_for(opts.base_url, started)
            folder, shown = run_folder(opts.output_dir, run_id, base)
            preset = options.PRESETS[opts.preset]
            info = RunInfo(run_id=folder.name, base_url=opts.base_url, plugin_version=version(DISTRIBUTION),
                           preset=opts.preset, model_configured=preset.model, effort_configured=preset.effort,
                           run_dir=folder, display_dir=shown, role=opts.role, usecase=opts.usecase)
            browser = BrowserSession(base_url=opts.base_url, messages=self.texts, headless=not opts.headed,
                                     viewport=opts.viewport, org=sf.org, opener=sf.opener)
            session = Session(info=info, texts=self.texts, limits=opts.limits, browser=browser, schema=self.schema,
                              passes=passes, rest=sf.connector, prefetch_roles=sf.prefetch_roles)
            try:
                text = await session.start(arguments)
            except BaseException as exc:  # any way out of a start puts the language back
                try:
                    with anyio.CancelScope(shield=True):
                        await session.close()
                finally:
                    self._note_restore(session)
                if isinstance(exc, SetupError):
                    return _result(self.texts.msg("error", message=session._redact(str(exc))), True)
                raise
            self.session = session
            return _result(text)

    async def record_agent(self, arguments: dict[str, Any]) -> types.CallToolResult:
        """Record what the explorer ran on in the current run's outputs. Never fails the run.
        The agent has stopped, so a run with passes gets its language back whatever happens here."""
        session = self.session
        if session is None:
            return _result(self.texts.msg("agent_not_recorded"))
        try:
            result = _result(self.texts.msg("agent_not_recorded"))
            observed = observe.observe(arguments, session.info.run_id, datetime.now().astimezone())
            if observed is not None:
                await session.record_observed(observed)
                result = _result(self.texts.msg("agent_recorded", run_id=session.info.run_id))
        except Exception as exc:  # the hook reports it; the run's outputs stay as they were
            result = _result(self.texts.msg("error", message=session._redact(sf_auth.mask_tokens(str(exc)))[:300]), True)
        try:
            await session.end_passes()
        except Exception as exc:  # the restore's own failure is in the run's outputs; never hide the result above
            result = _result(self.texts.msg("error", message=session._redact(sf_auth.mask_tokens(str(exc)))[:300]), True)
        self._note_restore(session)
        return result

    async def call(self, name: str, arguments: dict[str, Any] | None) -> types.CallToolResult:
        if name == "start_run":
            return await self.start_run(str((arguments or {}).get("arguments", "")))
        if name == RECORD_AGENT:
            return await self.record_agent(arguments or {})
        if name not in TOOL_NAMES:
            return _result(self.texts.msg("error", message=f"unknown tool {name}"), True)
        if self.session is None:
            return _result(self.texts.msg("no_run"), True)
        session = self.session
        try:
            result = await session.call(name, arguments)
        finally:
            self._note_restore(session)  # finish: now, while the note of a failed restore is still there
        return types.CallToolResult(content=[_content(b) for b in result["content"]],
                                    isError=bool(result.get("is_error")))

    def _note_restore(self, session: Session) -> None:
        """Remember a run whose language is not back; a later restore of the same run that works ends that."""
        passes = session.passes
        if passes is None or passes.restored is None:
            return
        if not passes.restored:
            if passes is not self.unrestored_run:
                self.unrestored_run, self.unrestored_note = passes, None
            self.unrestored = passes.restore_error
            note = sf_auth.pending_file(passes.role.username)
            if note is not None and os.path.lexists(note):  # once there, kept: a repeat may come after /i18n-setup
                self.unrestored_note = note
        elif passes is self.unrestored_run:
            self.unrestored = None

    def _note_is_gone(self) -> bool:
        """/i18n-setup put the language back and removed the note: it was there when the restore failed, and now its
        folder is there without it. Anything else (no note then, one that cannot be looked at) says nothing."""
        if self.unrestored_note is None:
            return False
        try:
            self.unrestored_note.lstat()
        except FileNotFoundError:
            return self.unrestored_note.parent.is_dir()
        except OSError:
            pass
        return False

    async def close(self) -> None:
        if self.session is not None:
            session, self.session = self.session, None
            try:
                await session.close()
            finally:
                self._note_restore(session)


def build_server(explorer: Explorer) -> Server:
    async def list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        result = types.ListToolsResult(tools=explorer.tools())
        startup.mark(startup.READY)  # releases the SessionStart hook, and with it the first prompt
        return result

    async def call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        return await explorer.call(params.name, params.arguments)

    return Server(SERVER_NAME, version=version(DISTRIBUTION), on_list_tools=list_tools, on_call_tool=call_tool)


async def _serve() -> None:
    explorer = Explorer()
    server = build_server(explorer)
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    finally:
        with anyio.CancelScope(shield=True):
            await explorer.close()


def main() -> None:
    anyio.run(_serve)
