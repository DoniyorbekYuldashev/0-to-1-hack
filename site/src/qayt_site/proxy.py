"""Read-only public gateway in front of the Qayt dashboard (8700) and the call service's voice demo (8702).

Only an allow-list is forwarded, GET/HEAD only: the dashboard pages, Qayt's read-only /api/* and the voice demo
(page, config, static files, WebSocket). Never forwarded: /internal/*, /mcp, POST /api/* (approvals, funnel runs,
"we fixed it" sends), the call service's /send /events /opt_out /status /transcript, and the SMS service at all.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass

import httpx

QAYT_API = re.compile(r"^/api/[A-Za-z0-9_\-/]{1,120}$")
DEMO_STATIC = re.compile(r"^/demo/static/[A-Za-z0-9_\-]{1,60}\.(js|css)$")
PASS_HEADERS = ("content-type", "cache-control", "etag", "last-modified")
EMBED_TAG = '<script src="/assets/embed.js" defer></script>'


@dataclass
class Target:
    upstream: str  # "qayt" | "call"
    path: str
    page: str | None = None  # analytics name when this is an HTML page
    ttl: float = 0.0  # shared micro-cache for JSON (seconds)


def route(path: str) -> Target | None:
    if path in ("/dashboard", "/dashboard/"):
        return Target("qayt", "/", page="/dashboard")
    if path in ("/winback", "/winback/"):
        return Target("qayt", "/winback", page="/winback")
    if path in ("/proof", "/proof/"):
        return Target("qayt", "/proof", page="/proof")
    if path == "/proof/chart.svg":
        return Target("qayt", path)
    if QAYT_API.match(path) and ".." not in path:
        # the live report is polled every 2 s by every open page: one upstream call per second at most
        return Target("qayt", path, ttl=1.5 if path == "/api/winback/report" else 20.0)
    if path in ("/demo", "/demo/"):
        return Target("call", "/demo", page="/demo")
    if path == "/demo/config":
        return Target("call", path, ttl=10.0)
    if DEMO_STATIC.match(path):
        return Target("call", path, ttl=60.0)
    return None


def rewrite_html(html: str, upstream_path: str) -> str:
    """Make proxied pages work under the public address and add the public-demo bar (assets/embed.js)."""
    html = html.replace("http://localhost:8702/demo", "/demo").replace("http://127.0.0.1:8702/demo", "/demo")
    if upstream_path in ("/winback", "/proof"):
        html = html.replace('<a href="/">', '<a href="/dashboard">', 1)
    if "</body>" in html:
        return html.replace("</body>", EMBED_TAG + "\n</body>", 1)
    return html + EMBED_TAG


def rewrite_demo_config(body: bytes, allowed: list[str]) -> bytes:
    """Public demo: only the allowed call samples (default: the interview), the allowed one first."""
    try:
        cfg = json.loads(body)
    except ValueError:
        return body
    samples = cfg.get("samples") or {}
    keep = [k for k in allowed if k in samples]
    if keep:
        cfg["samples"] = {k: samples[k] for k in keep}
        names = cfg.get("restaurant_names") or {}
        cfg["restaurant_names"] = {k: names[k] for k in keep if k in names}
    return json.dumps(cfg, ensure_ascii=False).encode()


class Upstreams:
    def __init__(self, qayt_url: str, call_url: str, sms_url: str) -> None:
        self.base = {"qayt": qayt_url, "call": call_url, "sms": sms_url}
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0),
                                      headers={"accept-encoding": "identity"})
        self._cache: dict[str, tuple[float, int, dict, bytes]] = {}
        self._health: tuple[float, dict] = (0.0, {})
        self._locks: dict[str, asyncio.Lock] = {}

    async def close(self) -> None:
        await self.http.aclose()

    def ws_url(self, path: str) -> str:
        return self.base["call"].replace("https://", "wss://", 1).replace("http://", "ws://", 1) + path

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
        for name in ("sms", "call", "qayt"):
            path = "/api/health" if name == "qayt" else "/health"
            try:
                r = await self.http.get(self.base[name] + path, timeout=3.0)
                data = r.json() if r.status_code == 200 else {}
                out[name] = {"up": r.status_code == 200, "dry_run": data.get("dry_run") if name != "qayt" else None,
                             "telephony": data.get("telephony"), "stt": data.get("stt"), "tts": data.get("tts")}
            except (httpx.HTTPError, ValueError):
                out[name] = {"up": False, "dry_run": None}
        self._health = (time.monotonic(), out)
        return out
