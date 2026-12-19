"""HTTP wrapper on port 8701."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
from contextlib import asynccontextmanager
from urllib.parse import parse_qsl

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .channel import Channel
from .messages import build_message, parse_time

log = logging.getLogger("outreach_sms")


def _same(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode(), expected.encode())


async def _payload(request: Request) -> dict:
    """Provider callbacks arrive as JSON or form data."""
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


def create_app(channel: Channel | None = None) -> FastAPI:
    channel = channel or Channel()
    settings = channel.settings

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
        yield
        task.cancel()

    def require_key(request: Request) -> None:
        if settings.api_key and not _same(
            request.headers.get("authorization", ""), f"Bearer {settings.api_key}"
        ):
            raise HTTPException(401, "missing or wrong API key")

    app = FastAPI(title="Refill SMS outreach", version="0.1.0", lifespan=lifespan)
    app.state.channel = channel
    protected = [Depends(require_key)]

    @app.get("/health")
    def health() -> dict:
        return {"channel": channel.name, "dry_run": settings.dry_run, "provider": settings.provider}

    @app.post("/estimate", dependencies=protected)
    def estimate(req: dict) -> dict:
        return channel.estimate(req)

    @app.post("/check", dependencies=protected)
    def check(req: dict) -> dict:
        # Contract v1.1: Refill may send "now" in the body so every service judges quiet hours on one clock.
        now = req.get("now")
        if now:
            try:
                moment = parse_time(now)
            except (TypeError, ValueError):
                raise HTTPException(400, "now must be an ISO time") from None
            return channel.check(req, moment)
        return channel.check(req)

    @app.post("/send", dependencies=protected)
    def send(req: dict) -> dict:
        return channel.send(req)

    @app.get("/status/{request_id}", dependencies=protected)
    def status(request_id: str):
        result = channel.status(request_id)
        if result["reason"] == "unknown_request":
            return JSONResponse(result, status_code=404)
        return result

    @app.post("/render", dependencies=protected)
    def render(data: dict) -> dict:
        """Build a template message: {language, restaurant_name, offer?, first_name?}."""
        try:
            message = build_message(
                data.get("language", ""),
                data.get("restaurant_name", ""),
                data.get("offer"),
                data.get("first_name"),
                settings.opt_out_contact,
            )
        except (TypeError, ValueError) as error:
            raise HTTPException(400, str(error)) from None
        return channel.estimate({"message": message, "language": data.get("language")})

    # PlayMobile posts statuses to <partner url>/status, hence the extra paths.
    # Decorators register bottom-up: /events/status must be matched before /events/{token}.
    @app.post("/events")
    @app.post("/events/{token}")
    @app.post("/events/{token}/status")
    @app.post("/events/status")
    async def events(request: Request) -> dict:
        token = request.path_params.get("token") or request.query_params.get("key", "")
        if settings.callback_secret and not _same(token, settings.callback_secret):
            raise HTTPException(403, "wrong callback secret")
        return await asyncio.to_thread(channel.handle_event, await _payload(request))

    return app
