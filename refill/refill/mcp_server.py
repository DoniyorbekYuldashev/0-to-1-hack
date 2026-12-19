"""Refill MCP server (official `mcp` SDK, MCPServer): the same tools the agent uses.

- stdio: for Claude Desktop. If the Refill web server is running (it owns the DuckDB file), tools are proxied
  to its REST API; otherwise they run in-process.
- streamable HTTP: mounted at /mcp inside the web server (`uv run refill web`), or standalone with
  `uv run refill mcp --transport http`.
Write tools only create approval requests; nothing reaches guests without the owner's tap.
"""
from __future__ import annotations

import functools
import json

import httpx
from mcp.server.mcpserver import MCPServer

from .config import env
from .tools import core  # noqa: F401  (registers tools)
from .tools.registry import TOOLS, to_json

INSTRUCTIONS = (
    "Refill is a growth agent for a restaurant on Delever. Use the tools to read the forecast, quiet and peak slots, "
    "guest segments, plan retention campaigns with expected profit, and measure real effects against control groups. "
    "Money is in UZS (so'm). Write tools (request_*) only ask the owner for approval."
)


def _api_url() -> str | None:
    url = env("REFILL_API_URL", "http://127.0.0.1:8700")
    try:
        r = httpx.get(f"{url}/api/health", timeout=1.5)
        if r.status_code == 200:
            return url
    except Exception:
        return None
    return None


def build(proxy_url: str | None = None) -> MCPServer:
    srv = MCPServer(name="refill", instructions=INSTRUCTIONS, version="0.1.0")
    for t in TOOLS.values():
        fn = t.fn
        if proxy_url:
            def make(name, f):
                @functools.wraps(f)
                def call(**kwargs):
                    r = httpx.post(f"{proxy_url}/api/tools/{name}", json=kwargs, timeout=120)
                    r.raise_for_status()
                    return json.dumps(r.json(), ensure_ascii=False)
                return call
            wrapped = make(t.name, fn)
        else:
            def make_local(f):
                @functools.wraps(f)
                def call(**kwargs):
                    return to_json(f(**kwargs))
                return call
            wrapped = make_local(fn)
        desc = t.description + (" [WRITE: creates an approval request only]" if t.kind == "write" else "")
        srv.add_tool(wrapped, name=t.name, description=desc, structured_output=False)
    return srv


def run_server(transport: str = "stdio", port: int = 8710) -> None:
    if transport == "stdio":
        build(proxy_url=_api_url()).run("stdio")
    else:
        build().run("streamable-http", host="127.0.0.1", port=port)
