"""Stub MCP server: one diagnostic tool, used to prove the plugin can launch it."""

from __future__ import annotations

import json
import os
import sys
from typing import Any

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

SERVER_NAME = "explorer"


async def _list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
    return types.ListToolsResult(tools=[
        types.Tool(name="diag", description="Report the server's runtime environment.",
                   inputSchema={"type": "object", "properties": {}}),
    ])


async def _call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    info = {
        "tool": params.name,
        "arguments": params.arguments,
        "cwd": os.getcwd(),
        "executable": sys.executable,
        "version": sys.version,
        "I18N_EXPLORER_PROJECT_DIR": os.environ.get("I18N_EXPLORER_PROJECT_DIR"),
        "UV_PROJECT_ENVIRONMENT": os.environ.get("UV_PROJECT_ENVIRONMENT"),
    }
    return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(info, indent=2))])


async def _serve() -> None:
    server = Server(SERVER_NAME, version="0.1.0", on_list_tools=_list_tools, on_call_tool=_call_tool)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    anyio.run(_serve)
