"""Read-only public gateway in front of the Refill dashboard (8700).

Only an allow-list is forwarded, GET/HEAD only: the dashboard pages (/dashboard, /quiet, /winback, /proof) and Refill's
read-only /api/*. Never forwarded: /internal/*, /mcp, POST /api/* (approvals, quiet-hours and win-back runs) and the
SMS service at all. The voice demo (interview calls) was removed in the Mindbox pivot.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass

import httpx

REFILL_API = re.compile(r"^/api/[A-Za-z0-9_\-/]{1,120}$")
PASS_HEADERS = ("content-type", "cache-control", "etag", "last-modified")
EMBED_TAG = '<script src="/assets/embed.js" defer></script>'


@dataclass
class Target:
    upstream: str  # "refill"
    path: str
    page: str | None = None  # analytics name when this is an HTML page
    ttl: float = 0.0  # shared micro-cache for JSON (seconds)


def route(path: str) -> Target | None:
    if path in ("/dashboard", "/dashboard/"):
        return Target("refill", "/", page="/dashboard")
    if path in ("/winback", "/winback/"):
        return Target("refill", "/winback", page="/winback")
    if path in ("/quiet", "/quiet/"):
        return Target("refill", "/quiet", page="/quiet")
    if path in ("/proof", "/proof/"):
        return Target("refill", "/proof", page="/proof")
    if path == "/proof/chart.svg":
        return Target("refill", path)
    if REFILL_API.match(path) and ".." not in path:
        return Target("refill", path, ttl=5.0)
    return None


def rewrite_html(html: str, upstream_path: str) -> str:
    """Make proxied pages work under the public address and add the public-demo bar (assets/embed.js)."""
    if upstream_path in ("/winback", "/proof", "/quiet"):
        html = html.replace('<a href="/">', '<a href="/dashboard">', 1)
    if "</body>" in html:
        return html.replace("</body>", EMBED_TAG + "\n</body>", 1)
    return html + EMBED_TAG


class Upstreams:
    def __init__(self, refill_url: str, sms_url: str) -> None:
        self.base = {"refill": refill_url, "sms": sms_url}
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0),
                                      headers={"accept-encoding": "identity"})
        self._cache: dict[str, tuple[float, int, dict, bytes]] = {}
        self._health: tuple[float, dict] = (0.0, {})
        self._locks: dict[str, asyncio.Lock] = {}

    async def close(self) -> None:
        await self.http.aclose()

    async def fetch(self, t: Target, query: str, headers: dict) -> tuple[int, dict, bytes]:
        url = self.base[t.upstream] + t.path + (f"?{query}" if query else "")
        if t.ttl:
            hit = self._cache.get(url)
            if hit and time.monotonic() - hit[0] < t.ttl:
                return hit[1], hit[2], hit[3]
            lock = self._locks.setdefault(url, asyncio.Lock())
            async with lock:  # many visitors, one upstream request
                hit = self._cache.get(url)
                if hit and time.monotonic() - hit[0] < t.ttl:
                    return hit[1], hit[2], hit[3]
                out = await self._get(url, headers)
                if out[0] == 200:
                    if len(self._cache) > 500:
                        self._cache.clear()
                    self._cache[url] = (time.monotonic(), *out)
                return out
        return await self._get(url, headers)

    async def _get(self, url: str, headers: dict) -> tuple[int, dict, bytes]:
        try:
            r = await self.http.get(url, headers=headers)
        except httpx.HTTPError:
            return 502, {"content-type": "application/json"}, b'{"error": "service unavailable"}'
        keep = {k: v for k, v in r.headers.items() if k.lower() in PASS_HEADERS}
        return r.status_code, keep, r.content

    async def health(self, max_age: float = 30.0) -> dict:
        """Dry-run status of the channel services, cached. None = service did not answer."""
        at, val = self._health
        if val and time.monotonic() - at < max_age:
            return val
        out: dict = {}
        for name in ("sms", "refill"):
            path = "/api/health" if name == "refill" else "/health"
            try:
                r = await self.http.get(self.base[name] + path, timeout=3.0)
                data = r.json() if r.status_code == 200 else {}
                out[name] = {"up": r.status_code == 200, "dry_run": data.get("dry_run") if name != "refill" else None}
            except (httpx.HTTPError, ValueError):
                out[name] = {"up": False, "dry_run": None}
        self._health = (time.monotonic(), out)
        return out
