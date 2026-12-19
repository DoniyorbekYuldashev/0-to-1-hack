"""Read-only Delever MCP client: every call passes guard.check first, with bounded concurrency and retries."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any

from ..config import env
from . import guard


def url() -> str:
    return env("DELEVER_MCP_URL", "https://mcp.delever.uz/mcp")


def _to_python(res) -> Any:
    sc = getattr(res, "structured_content", None)
    if sc:
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    texts = [c.text for c in (getattr(res, "content", None) or []) if getattr(c, "type", "") == "text"]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except Exception:
        return joined


class Reader:
    """Wraps an MCP client (or any object with `async call_tool(name, args)`); only allowlisted reads pass."""

    def __init__(self, client, concurrency: int = 4) -> None:
        self._client = client
        self._sem = asyncio.Semaphore(concurrency)
        self.calls = 0

    async def call(self, name: str, args: dict | None = None, retries: int = 3) -> Any:
        guard.check(name)
        last: Exception | None = None
        for attempt in range(retries):
            async with self._sem:
                try:
                    res = await self._client.call_tool(name, args or {})
                    self.calls += 1
                    if getattr(res, "is_error", False) or getattr(res, "isError", False):
                        raise RuntimeError(f"{name} failed: {str(_to_python(res))[:200]}")
                    data = _to_python(res)
                    if isinstance(data, dict) and data.get("success") is False:
                        raise RuntimeError(f"{name} failed: {str(data.get('error') or data)[:200]}")
                    return data.get("data", data) if isinstance(data, dict) and "success" in data else data
                except guard.DeleverWriteRefused:
                    raise
                except Exception as e:  # network blips, rate limits
                    last = e
            await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"Delever {name} failed after {retries} tries: {last}")


@asynccontextmanager
async def open_reader(interactive: bool = False, concurrency: int = 4):
    """Signed-in reader. DELEVER_MCP_KEY (Bearer) if set, else the OAuth tokens from `refill delever-login`."""
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    key = env("DELEVER_MCP_KEY")
    if key:
        http = create_mcp_http_client(headers={"Authorization": f"Bearer {key}"})
    else:
        from . import auth
        http = create_mcp_http_client(auth=auth.provider(url(), interactive))
    async with http:
        async with Client(streamable_http_client(url(), http_client=http)) as client:
            yield Reader(client, concurrency)


async def whoami(interactive: bool = False) -> dict:
    """Sign in if needed and return the tenant name and branch count (no personal data)."""
    async with open_reader(interactive=interactive) as r:
        rest = await r.call("get_restaurant")
        br = await r.call("get_branches", {"limit": 100})
    items = (br or {}).get("items", [])
    return {"restaurant": (rest or {}).get("name"), "branches": len(items),
            "active_branches": sum(1 for b in items if b.get("is_active", False))}
