"""HTTP wrapper on port 8702: the contract endpoints plus the browser voice demo (/demo)."""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .channel import CallChannel
from .config import PROJECT_DIR
from .timeutil import parse_time
from .voice.session import VoiceSession, demo_request
from .voice.stt import make_stt
from .voice.tts import make_tts

log = logging.getLogger("outreach_call")
WEB_DIR = Path(__file__).parent / "web"
SAMPLES_DIR = PROJECT_DIR / "samples"


def _same(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode(), expected.encode())


async def _payload(request: Request) -> dict:
    """Carrier callbacks arrive as JSON or form data."""
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        return {key: str(value) for key, value in (await request.form()).items()}
    body = await request.body()
    if content_type.startswith("application/x-www-form-urlencoded"):
        return dict(parse_qsl(body.decode("utf-8", "replace")))
    try:
        data = json.loads(body)
    except ValueError:
        raise HTTPException(400, "body must be JSON or form data") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "body must be a JSON object")
    return data


def load_samples() -> dict[str, dict]:
    order = {"uz": 0, "ru": 1, "cyrl": 2, "nooffer": 3, "interview": 4}
    paths = sorted(SAMPLES_DIR.glob("request_*.json"), key=lambda p: (order.get(p.stem[8:], 9), p.stem))
    return {path.stem.removeprefix("request_"): json.loads(path.read_text(encoding="utf-8")) for path in paths}


def warm_tts_cache(channel: CallChannel, tts) -> int:
    """Synthesize every script line of the demo samples, once, into the disk cache. Agent turns are template
    lines joined by spaces and the session speaks sentence by sentence, so caching each template covers all turns
    (only an LLM bridge sentence can be new)."""
    from .voice.prewarm import request_lines, warm
    from .voice.session import demo_request

    jobs: set[tuple[str, str]] = set()
    for sample in load_samples().values():
        req = demo_request(sample, language=None, reuse_guest=True)
        # Interview calls are demoed in all three languages from one sample.
        langs = ("uz", "ru") if req.get("purpose") == "interview" else None
        jobs |= request_lines(channel, req, langs)
    done = warm(tts, jobs)
    log.warning("TTS cache warm: %d/%d demo lines ready", done, len(jobs))
    return done


def create_app(channel: CallChannel | None = None, *, demo_ignore_hours: bool = False, stt=None, tts=None,
               warm_tts: bool = True) -> FastAPI:
    channel = channel or CallChannel()
    settings = channel.settings
    data_dir = Path(settings.db_path).parent
    stt = stt or make_stt(settings)
    tts = tts or make_tts(settings, cache_dir=str(data_dir / "tts_cache"))

    async def scheduler() -> None:
        while True:
            try:
                await asyncio.to_thread(channel.run_due)
            except Exception:
                log.exception("queue run failed")
            await asyncio.sleep(settings.scheduler_seconds)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(scheduler())
        if warm_tts and tts.providers:
            # Script lines repeat, so synthesizing the demo samples' lines once makes stage turns instant.
            asyncio.get_running_loop().run_in_executor(None, warm_tts_cache, channel, tts)
        yield
        task.cancel()

    def require_key(request: Request) -> None:
        if settings.api_key and not _same(request.headers.get("authorization", ""), f"Bearer {settings.api_key}"):
            raise HTTPException(401, "missing or wrong API key")

    app = FastAPI(title="Refill AI call outreach", version="0.1.0", lifespan=lifespan)
    app.state.channel = channel
    protected = [Depends(require_key)]

    # ---------------------------------------------------------------- contract

    @app.get("/health")
    def health() -> dict:
        return {"channel": channel.name, "dry_run": settings.dry_run, "telephony": settings.telephony,
                "stt": stt.names, "tts": tts.names, "nlu": getattr(channel.nlu, "name", "?")}

    @app.post("/estimate", dependencies=protected)
    def estimate(req: dict) -> dict:
        return channel.estimate(req)

    @app.post("/check", dependencies=protected)
    def check(req: dict, now: str | None = None) -> dict:
        try:
            moment = parse_time(now) if now else None
        except (TypeError, ValueError):
            raise HTTPException(400, "now must be an ISO time") from None
        return channel.check(req, moment)

    @app.post("/send", dependencies=protected)
    def send(req: dict) -> dict:
        return channel.send(req)

    @app.get("/status/{request_id}", dependencies=protected)
    def status(request_id: str):
        result = channel.status(request_id)
        if result["reason"] == "unknown_request":
            return JSONResponse(result, status_code=404)
        return result

    @app.get("/calls/{request_id}/transcript", dependencies=protected)
    def transcript(request_id: str):
        lines = channel.transcript(request_id)
        if lines is None:
            raise HTTPException(404, "unknown request_id")
        return {"request_id": request_id, "transcript": lines}

    @app.post("/opt_out", dependencies=protected)
    def opt_out(data: dict) -> dict:
        """Manual opt-out (restaurant staff, another channel): {"guest_ref", "restaurant_id"?}."""
        guest_ref = str(data.get("guest_ref") or "")
        if not guest_ref:
            raise HTTPException(400, "guest_ref is required")
        return {"ok": True, "cancelled": channel.opt_out(guest_ref, data.get("restaurant_id"), source="api")}

    @app.post("/events")
    @app.post("/events/{token}")
    async def events(request: Request) -> dict:
        token = request.path_params.get("token") or request.query_params.get("key", "")
        if settings.callback_secret and not _same(token, settings.callback_secret):
            raise HTTPException(403, "wrong callback secret")
        return await asyncio.to_thread(channel.handle_event, await _payload(request))

    # ---------------------------------------------------------------- browser voice demo (no phone line)

    app.mount("/demo/static", StaticFiles(directory=WEB_DIR), name="demo-static")

    @app.middleware("http")
    async def demo_no_cache(request: Request, call_next):
        # The stage browser must never run a stale demo.js after an edit: revalidate every time (ETag -> 304).
        response = await call_next(request)
        if request.url.path.startswith("/demo"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/demo")
    def demo_page():
        return FileResponse(WEB_DIR / "demo.html")

    @app.get("/demo/config")
    def demo_config() -> dict:
        names = {key: channel.restaurant_name(sample) for key, sample in load_samples().items()}
        return {"samples": load_samples(), "restaurant_names": names, "ignore_hours": demo_ignore_hours,
                "stt": stt.names, "tts": tts.names, "nlu": getattr(channel.nlu, "name", "?"),
                "max_call_seconds": settings.max_call_seconds}

    @app.websocket("/demo/ws")
    async def demo_ws(ws: WebSocket) -> None:
        await ws.accept()
        lock = asyncio.Lock()

        async def send(message: dict) -> None:
            async with lock:
                await ws.send_text(json.dumps(message, ensure_ascii=False))

        session = VoiceSession(channel, stt, tts, send, latency_log=data_dir / "latency.jsonl")
        try:
            while True:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    await session.on_audio(message["bytes"])
                    continue
                data = json.loads(message.get("text") or "{}")
                kind = data.get("type")
                if kind == "start":
                    samples = load_samples()
                    sample = samples.get(data.get("sample") or "uz") or next(iter(samples.values()))
                    req = demo_request(sample, language=data.get("language"), reuse_guest=bool(data.get("reuse_guest")),
                                       now=channel.clock())
                    await session.start(req, ignore_hours=bool(data.get("ignore_hours")))
                elif kind == "text":
                    await session.on_text(str(data.get("text") or ""), str(data.get("source") or "typed"))
                elif kind == "silence":
                    await session.on_silence()
                elif kind == "peek":  # audio up to the guest's first pause: transcribe while the wait runs
                    session.on_peek(int(data.get("id") or 0), base64.b64decode(data.get("b64") or ""))
                elif kind == "final_peek":  # the turn ended with no new speech since that peek
                    await session.on_final_peek(int(data.get("id") or 0), fast=bool(data.get("fast")))
                elif kind == "heard":  # the browser's mouth-to-ear measurement for a turn
                    session.on_heard(int(data.get("turn") or 0), int(data.get("ms") or 0))
                elif kind == "hangup":
                    await session.hangup()
        except WebSocketDisconnect:
            pass
        finally:
            await session.hangup()

    return app
