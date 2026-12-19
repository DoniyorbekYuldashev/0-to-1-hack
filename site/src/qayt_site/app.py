"""Public walkthrough site + read-only gateway (port 8703).

GET /                 the guided walkthrough (uz / ru / en)
GET /dashboard, /winback, /api/*   Qayt dashboard, read-only (proxied)
GET /demo, WS /demo/ws             voice demo, interview only, rate-limited (proxied)
GET /p/status, /p/sms              walkthrough data (dry-run state, SMS samples)
POST /p/pilot, /p/event, /p/unlock pilot request, step beacon, demo access code
GET /admin                         private counts (SITE_ADMIN_TOKEN)
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import hmac
import io
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import websockets
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from . import admin_page, demo_data
from .config import ROOT, STATIC_DIR, Settings
from .proxy import Upstreams, rewrite_demo_config, rewrite_html, route
from .ratelimit import Limiter, Slots
from .store import Store

log = logging.getLogger("qayt_site")

LANGS = ("uz", "ru", "en")
EVENT_KINDS = {"step_view", "lang", "demo_open", "cta", "sms_more", "report_open"}
CONSENT_V1 = "v1: contact me about a Qayt pilot; stored only for this, deleted on request"
TG = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{4,31})$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,120}\.[A-Za-z]{2,24}$")
PHONEISH = re.compile(r"\+?\d[\d\s\-().]{7,}\d")


def has_phone(text: str) -> bool:
    return any(sum(c.isdigit() for c in m.group()) >= 9 for m in PHONEISH.finditer(text))
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "x-frame-options": "SAMEORIGIN",
    "permissions-policy": "microphone=(self), camera=(), geolocation=(), payment=()",
}


def create_app(settings: Settings | None = None, store: Store | None = None) -> FastAPI:
    s = settings or Settings.from_env()
    st = store or Store(s.db_path)
    lim = Limiter()
    slots = Slots()
    up = Upstreams(s.qayt_url, s.call_url, s.sms_url)
    sms_cache: dict = {"at": 0.0, "val": None}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await up.close()

    app = FastAPI(title="Qayt site", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.settings, app.state.store, app.state.limiter, app.state.upstreams = s, st, lim, up

    # ------------------------------------------------------------------ helpers

    def ip_of(conn) -> str:
        if s.trust_proxy:
            xff = conn.headers.get("x-forwarded-for", "")
            if xff:
                return xff.split(",")[-1].strip()[:64]
        return (conn.client.host if conn.client else "0.0.0.0")[:64]

    def ua_of(conn) -> str:
        return (conn.headers.get("user-agent") or "")[:300]

    def is_https(conn) -> bool:
        proto = conn.headers.get("x-forwarded-proto", "") if s.trust_proxy else ""
        return proto == "https" or conn.url.scheme in ("https", "wss")

    def lang_of(request: Request) -> str:
        q = request.query_params.get("lang") or request.cookies.get("qlang") or ""
        if q in LANGS:
            return q
        al = (request.headers.get("accept-language") or "").lower()
        for code in re.findall(r"([a-z]{2})(?:-[a-z]+)?", al):
            if code in LANGS:
                return code
        return s.default_lang

    def ref_of(request: Request) -> str:
        ref = request.headers.get("referer") or ""
        host = urlparse(ref).hostname or ""
        own = (request.headers.get("host") or "").split(":")[0]
        return "" if not host or host == own else host[:120]

    def sign(value: str) -> str:
        return hmac.new(s.secret.encode(), value.encode(), hashlib.sha256).hexdigest()

    def make_cookie(kind: str, days: int) -> str:
        exp = int(time.time()) + days * 86400
        v = f"{kind}:{exp}"
        return f"{v}.{sign(v)}"

    def cookie_ok(raw: str | None, kind: str) -> bool:
        if not raw or "." not in raw:
            return False
        v, sig = raw.rsplit(".", 1)
        if not hmac.compare_digest(sig, sign(v)):
            return False
        k, _, exp = v.partition(":")
        return k == kind and exp.isdigit() and int(exp) > time.time()

    def set_cookie(resp: Response, request: Request, name: str, value: str, days: int, path: str = "/") -> None:
        resp.set_cookie(name, value, max_age=days * 86400, path=path, httponly=True, samesite="strict",
                        secure=is_https(request))

    def limited(key: str, limit: int, window: float) -> JSONResponse | None:
        if not s.public_mode or lim.allow(key, limit, window):
            return None
        return JSONResponse({"error": "rate_limited", "retry_after": lim.retry_after(key, window)}, status_code=429,
                            headers={"retry-after": str(lim.retry_after(key, window))})

    def demo_unlocked(conn) -> bool:
        return not s.demo_code or cookie_ok(conn.cookies.get("qdemo"), "demo")

    @app.middleware("http")
    async def headers_mw(request: Request, call_next):
        resp = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp

    # ------------------------------------------------------------------ the walkthrough

    app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")

    @app.get("/")
    async def index(request: Request):
        lang = lang_of(request)
        await asyncio.to_thread(st.pageview, "/", ip=ip_of(request), ua=ua_of(request), lang=lang,
                                ref=ref_of(request))
        return FileResponse(STATIC_DIR / "index.html", headers={"cache-control": "no-cache"})

    @app.get("/robots.txt")
    async def robots():
        return PlainTextResponse("User-agent: *\nAllow: /$\nDisallow: /admin\nDisallow: /api/\nDisallow: /p/\n")

    @app.get("/healthz")
    async def healthz():
        h = await up.health(max_age=10)
        return {"ok": True, "upstreams": {k: v.get("up") for k, v in h.items()}}

    @app.get("/p/status")
    async def status(request: Request):
        h = await up.health()
        return {
            "public_mode": s.public_mode,
            "services": {k: {"up": v.get("up"), "dry_run": v.get("dry_run")} for k, v in h.items()},
            "voice": {"stt": (h.get("call") or {}).get("stt") or [], "tts": (h.get("call") or {}).get("tts") or []},
            "demo_ready": demo_ready(h),
            "demo_code_required": bool(s.demo_code), "demo_unlocked": demo_unlocked(request),
            "limits": {"calls_per_hour": s.calls_per_hour, "call_max_seconds": s.call_max_seconds},
            "lang": lang_of(request),
        }

    def demo_ready(h: dict) -> bool:
        call = h.get("call") or {}
        return bool(call.get("up")) and (call.get("dry_run") is True or not s.public_mode)

    @app.get("/p/sms")
    async def sms(request: Request):
        if (r := limited(f"api:{ip_of(request)}", s.api_per_min, 60)) is not None:
            return r
        if sms_cache["val"] is None or time.monotonic() - sms_cache["at"] > 15:
            sms_cache["val"] = await asyncio.to_thread(demo_data.sms_samples, s.winback_db,
                                                       str(ROOT / "qayt" / "qayt" / "outreach" / "messages.py"), 9)
            sms_cache["at"] = time.monotonic()
        return JSONResponse(sms_cache["val"])

    @app.post("/p/event")
    async def event(request: Request):
        if (r := limited(f"ev:{ip_of(request)}", s.events_per_min, 60)) is not None:
            return r
        try:
            data = json.loads((await request.body())[:2000] or b"{}")
        except ValueError:
            return JSONResponse({"ok": False}, status_code=400)
        kind = str(data.get("kind") or "")
        if kind not in EVENT_KINDS:
            return JSONResponse({"ok": False}, status_code=400)
        detail = re.sub(r"[^A-Za-z0-9_\-:. ]", "", str(data.get("detail") or ""))[:60]
        await asyncio.to_thread(st.event, kind, detail, ip=ip_of(request), ua=ua_of(request))
        return {"ok": True}

    @app.post("/p/pilot")
    async def pilot(request: Request):
        ip = ip_of(request)
        if (r := limited(f"pilot:{ip}", s.pilot_per_hour, 3600)) is not None:
            return r
        try:
            data = json.loads((await request.body())[:4000] or b"{}")
        except ValueError:
            return JSONResponse({"ok": False, "error": "bad_request"}, status_code=400)
        if str(data.get("website") or "").strip():  # honeypot: bots fill every field
            return {"ok": True}
        errors, clean = validate_pilot(data)
        if errors:
            return JSONResponse({"ok": False, "errors": errors}, status_code=422)
        clean["lang"] = data.get("lang") if data.get("lang") in LANGS else lang_of(request)
        await asyncio.to_thread(st.add_pilot, clean, ip=ip, ua=ua_of(request))
        await asyncio.to_thread(st.event, "pilot_submit", clean["lang"], ip=ip, ua=ua_of(request))
        log.info("pilot request stored")  # no contents in logs
        return {"ok": True}

    @app.post("/p/unlock")
    async def unlock(request: Request):
        if (r := limited(f"unlock:{ip_of(request)}", 10, 3600)) is not None:
            return r
        try:
            code = str(json.loads((await request.body())[:500] or b"{}").get("code") or "").strip()
        except ValueError:
            code = ""
        if not s.demo_code:
            return {"ok": True}
        if not code or not hmac.compare_digest(code.encode(), s.demo_code.encode()):
            return JSONResponse({"ok": False}, status_code=403)
        resp = JSONResponse({"ok": True})
        set_cookie(resp, request, "qdemo", make_cookie("demo", 7), 7)
        return resp

    # ------------------------------------------------------------------ private counts

    @app.get("/admin")
    async def admin(request: Request):
        if not s.admin_token:
            return HTMLResponse(admin_page.disabled(), status_code=404)
        if not cookie_ok(request.cookies.get("qadmin"), "admin"):
            return HTMLResponse(admin_page.login(bool(request.query_params.get("bad"))))
        stats = await asyncio.to_thread(st.stats)
        pilots = await asyncio.to_thread(st.pilots)
        h = await up.health(max_age=5)
        return HTMLResponse(admin_page.render(stats, pilots, h, s), headers={"cache-control": "no-store"})

    @app.post("/admin/login")
    async def admin_login(request: Request):
        if (r := limited(f"admin:{ip_of(request)}", 10, 3600)) is not None:
            return r
        form = await request.form()
        token = str(form.get("token") or "")
        if not s.admin_token or not hmac.compare_digest(token.encode(), s.admin_token.encode()):
            return RedirectResponse("/admin?bad=1", status_code=303)
        resp = RedirectResponse("/admin", status_code=303)
        set_cookie(resp, request, "qadmin", make_cookie("admin", 1), 1)
        return resp

    @app.post("/admin/logout")
    async def admin_logout():
        resp = RedirectResponse("/admin", status_code=303)
        resp.delete_cookie("qadmin", path="/")
        return resp

    def admin_ok(request: Request) -> bool:
        if not s.admin_token:
            return False
        bearer = request.headers.get("authorization", "")
        return cookie_ok(request.cookies.get("qadmin"), "admin") or (
            bearer.startswith("Bearer ") and hmac.compare_digest(bearer[7:].encode(), s.admin_token.encode()))

    @app.get("/admin/stats.json")
    async def admin_stats(request: Request):
        if not admin_ok(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return {"stats": await asyncio.to_thread(st.stats), "pilots": await asyncio.to_thread(st.pilots)}

    @app.get("/admin/pilots.csv")
    async def admin_csv(request: Request):
        if not admin_ok(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        rows = await asyncio.to_thread(st.pilots)
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["id", "created_at", "restaurant", "city", "branches", "contact",
                                            "contact_kind", "lang", "consent"])
        w.writeheader()
        w.writerows(rows)
        return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                        headers={"content-disposition": "attachment; filename=qayt-pilots.csv",
                                 "cache-control": "no-store"})

    @app.get("/stats")
    async def public_stats():
        if not s.public_stats:
            return JSONResponse({"error": "not found"}, status_code=404)
        x = await asyncio.to_thread(st.stats)
        return {"pilot_requests": x["pilots"], "page_views": x["views"], "visitor_days": x["visitor_days"],
                "demo_calls": x["events"].get("demo_call_start", 0), "per_day": [
                    {"day": d["day"], "views": d["views"], "visitors": d["visitors"], "pilots": d["pilots"]}
                    for d in x["per_day"]]}

    # ------------------------------------------------------------------ read-only gateway

    @app.api_route("/dashboard", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    @app.api_route("/dashboard/", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    @app.api_route("/winback", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    @app.api_route("/api/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    @app.api_route("/demo", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    @app.api_route("/demo/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    async def gateway(request: Request):
        t = route(request.url.path)
        if t is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        if request.method not in ("GET", "HEAD"):
            return JSONResponse({"error": "read_only", "message": "Public demo: read-only. Nothing is sent from "
                                 "the web; SMS and calls stay in dry-run."}, status_code=405)
        ip = ip_of(request)
        if (r := limited(f"api:{ip}", s.api_per_min, 60)) is not None:
            return r
        if t.upstream == "call" and t.page and s.demo_code and not demo_unlocked(request):
            return RedirectResponse("/?unlock=1#step-4", status_code=303)
        fwd = {k: v for k, v in request.headers.items() if k in ("accept", "accept-language")}
        status_code, headers, body = await up.fetch(t, request.url.query, fwd)
        if t.page and status_code == 200:
            embedded = request.headers.get("sec-fetch-dest") == "iframe"
            await asyncio.to_thread(st.pageview, t.page + (" (embedded)" if embedded else ""), ip=ip,
                                    ua=ua_of(request), lang=request.cookies.get("qlang"), ref=ref_of(request))
            if t.upstream == "call" and not embedded:
                await asyncio.to_thread(st.event, "demo_open", "page", ip=ip, ua=ua_of(request))
        ctype = headers.get("content-type", "")
        if status_code == 200 and ctype.startswith("text/html"):
            body = rewrite_html(body.decode("utf-8", "replace"), t.path).encode()
            headers["cache-control"] = "no-cache"
        elif status_code == 200 and t.path == "/demo/config":
            body = rewrite_demo_config(body, s.demo_samples)
        headers.pop("content-length", None)
        return Response(body if request.method == "GET" else b"", status_code=status_code, headers=headers)

    @app.websocket("/demo/ws")
    async def demo_ws(ws: WebSocket):
        await voice_proxy(ws)

    async def voice_proxy(ws: WebSocket) -> None:
        ip, ua = ip_of(ws), ua_of(ws)
        await ws.accept()

        async def refuse(reason: str) -> None:
            # the demo page prints a blocked "check" message: "Blocked by the rules: <reason>"
            try:
                await ws.send_text(json.dumps({"type": "check", "check": {}, "ignore_hours": False,
                                               "result": {"status": "blocked", "reason": reason}}))
                await ws.close(code=1008)
            except Exception:  # noqa: BLE001
                pass

        if not demo_unlocked(ws):
            return await refuse("demo access code needed: enter it on the main page")
        if s.public_mode:
            h = await up.health(max_age=15)
            if not demo_ready(h):
                return await refuse("voice demo is offline or not in dry-run")
        if not slots.acquire(ip, s.calls_concurrent_per_ip if s.public_mode else 99,
                             s.calls_concurrent_total if s.public_mode else 99):
            return await refuse("too many demo calls right now, try again in a minute")
        started = time.monotonic()
        calls = 0
        try:
            try:
                upstream = await websockets.connect(up.ws_url("/demo/ws"), max_size=8 * 1024 * 1024,
                                                    open_timeout=10, ping_interval=20)
            except Exception:  # noqa: BLE001
                return await refuse("voice demo is offline")
            budget = s.call_max_mb * 1024 * 1024
            used = 0

            async def client_to_upstream() -> None:
                nonlocal used, calls
                while True:
                    msg = await ws.receive()
                    if msg.get("type") == "websocket.disconnect":
                        return
                    if msg.get("bytes") is not None:
                        used += len(msg["bytes"])
                        if used > budget:
                            await upstream.send(json.dumps({"type": "hangup", "reason": "demo_audio_limit"}))
                            return
                        await upstream.send(msg["bytes"])
                        continue
                    text = msg.get("text")
                    if text is None:
                        continue
                    used += len(text)
                    if used > budget:
                        await upstream.send(json.dumps({"type": "hangup", "reason": "demo_audio_limit"}))
                        return
                    try:
                        data = json.loads(text)
                    except ValueError:
                        continue
                    kind = data.get("type")
                    if kind == "start":
                        if s.public_mode and not (lim.allow("calls:all", s.calls_per_hour * 10, 3600)
                                                  and lim.allow(f"calls:{ip}", s.calls_per_hour, 3600)):
                            await refuse(f"demo limit reached ({s.calls_per_hour} calls per hour), try later")
                            return
                        if s.demo_samples and data.get("sample") not in s.demo_samples:
                            data["sample"] = s.demo_samples[0]
                        calls += 1
                        await asyncio.to_thread(st.event, "demo_call_start", str(data.get("language") or ""),
                                                ip=ip, ua=ua)
                    elif kind == "text":
                        data["text"] = str(data.get("text") or "")[:600]
                    await upstream.send(json.dumps(data, ensure_ascii=False))

            async def upstream_to_client() -> None:
                async for m in upstream:
                    if isinstance(m, bytes):
                        await ws.send_bytes(m)
                    else:
                        await ws.send_text(m)

            async def time_cap() -> None:
                await asyncio.sleep(s.call_max_seconds)
                try:
                    await upstream.send(json.dumps({"type": "hangup", "reason": "demo_time_limit"}))
                except Exception:  # noqa: BLE001
                    return
                await asyncio.sleep(8)  # let the result and insight arrive

            tasks = [asyncio.create_task(c()) for c in (client_to_upstream, upstream_to_client, time_cap)]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if tasks[0] in done and not tasks[1].done():
                # the visitor left or hung up: give the call service a moment to finish (insight -> report)
                try:
                    await asyncio.wait_for(asyncio.shield(tasks[1]), timeout=3)
                except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                    pass
            for t in pending:
                t.cancel()
            await upstream.close()
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass
        except WebSocketDisconnect:
            pass
        finally:
            slots.release(ip)
            if calls:
                await asyncio.to_thread(st.event, "demo_call_end", f"{int(time.monotonic() - started)}s",
                                        ip=ip, ua=ua)

    return app


def validate_pilot(data: dict) -> tuple[dict, dict]:
    errors: dict[str, str] = {}

    def text(name: str, lo: int, hi: int) -> str:
        v = re.sub(r"\s+", " ", str(data.get(name) or "")).strip()
        if not lo <= len(v) <= hi:
            errors[name] = "length"
        elif has_phone(v):
            errors[name] = "no_phone"
        return v

    restaurant = text("restaurant", 2, 120)
    city = text("city", 2, 60)
    try:
        branches = int(str(data.get("branches") or "").strip())
        if not 1 <= branches <= 1000:
            raise ValueError
    except ValueError:
        branches = 0
        errors["branches"] = "range"
    raw = str(data.get("contact") or "").strip()
    raw = re.sub(r"^(https?://)?(t\.me|telegram\.me)/", "@", raw, flags=re.I)
    contact, kind = "", ""
    if has_phone(raw) or re.fullmatch(r"[\d\s+\-()]{7,}", raw):
        errors["contact"] = "no_phone"
    elif EMAIL.fullmatch(raw):
        contact, kind = raw.lower(), "email"
    elif m := TG.fullmatch(raw):
        contact, kind = "@" + m.group(1), "telegram"
    else:
        errors["contact"] = "format"
    if data.get("consent") is not True:
        errors["consent"] = "required"
    return errors, {"restaurant": restaurant, "city": city, "branches": branches, "contact": contact,
                    "contact_kind": kind, "consent": CONSENT_V1}
