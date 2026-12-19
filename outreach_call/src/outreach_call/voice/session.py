"""One voice call in the browser demo: utterance audio in -> STT -> script/NLU -> TTS audio out, with timings.

Transport-agnostic: `send` is any async callable taking a JSON-able dict, so a phone media stream (Twilio /
Asterisk WebSocket) can drive the same session later.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path

from ..channel import CallChannel
from ..dialog.script import AgentTurn, CallScript
from ..privacy import scrub
from ..timeutil import iso, now_tashkent, parse_time
from .audio import duration_sec
from .stt import RATE, FallbackSTT, STTError
from .tts import FallbackTTS, TTSError

log = logging.getLogger("outreach_call.voice")

Send = Callable[[dict], Awaitable[None]]
_NO_DIGITS = str.maketrans("0123456789", "ghijklmnop")


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    return parts or [text]


class VoiceSession:
    def __init__(self, channel: CallChannel, stt: FallbackSTT, tts: FallbackTTS, send: Send,
                 latency_log: Path | None = None) -> None:
        self.channel = channel
        self.stt = stt
        self.tts = tts
        self.send = send
        self.latency_log = latency_log
        self.script: CallScript | None = None
        self.request_id = ""
        self.answered_at = 0.0
        self.turn_no = 0
        self.finished = False

    # ---- lifecycle ----

    async def start(self, req: dict, *, ignore_hours: bool) -> None:
        self.request_id = req["request_id"]
        check = await asyncio.to_thread(self.channel.check, req)
        result, script = await asyncio.to_thread(self.channel.open_call, req, ignore_hours=ignore_hours)
        await self.send({"type": "check", "check": check, "ignore_hours": ignore_hours, "result": result,
                         "stt": self.stt.names, "tts": self.tts.names, "nlu": getattr(self.channel.nlu, "name", "?")})
        if script is None:
            self.finished = True
            await self.send({"type": "result", "result": result, "transcript": []})
            return
        self.script = script
        self.answered_at = time.perf_counter()
        await self._speak(script.start(), started=time.perf_counter(), timings={})

    async def on_audio(self, pcm16: bytes) -> None:
        if not self._live():
            return
        received = time.perf_counter()
        seconds = duration_sec(pcm16, RATE)
        try:
            res = await asyncio.to_thread(self.stt.transcribe, pcm16, self.script.ctx.lang)
        except STTError as error:
            await self.send({"type": "stt_error", "message": str(error)})
            return
        await self._hear(res.text, received, {"stt_ms": res.ms, "stt_provider": res.provider,
                                              "speech_sec": round(seconds, 2), "stt_errors": res.errors})

    async def on_text(self, text: str, source: str) -> None:
        if self._live():
            await self._hear(text, time.perf_counter(), {"stt_provider": source, "stt_ms": 0})

    async def on_silence(self) -> None:
        if self._live():
            await self._hear("", time.perf_counter(), {"stt_provider": "silence", "stt_ms": 0})

    async def hangup(self) -> None:
        if self.script and not self.finished:
            await self._finish()

    def _live(self) -> bool:
        if self.script is None or self.finished:
            return False
        if time.perf_counter() - self.answered_at > self.channel.settings.max_call_seconds:
            asyncio.ensure_future(self._finish())
            return False
        return True

    # ---- turns ----

    async def _hear(self, text: str, received: float, timings: dict) -> None:
        self.turn_no += 1
        await self.send({"type": "guest", "text": scrub(text), "turn": self.turn_no, **timings})
        nlu_started = time.perf_counter()
        turn = await asyncio.to_thread(self.script.hear, text)
        u = turn.understanding
        timings |= {"nlu_ms": int((time.perf_counter() - nlu_started) * 1000),
                    "intent": u.intent if u else None, "objection": u.objection if u else None,
                    "question": u.question if u else None, "nlu_source": u.source if u else None}
        await self._speak(turn, started=received, timings=timings)

    async def _speak(self, turn: AgentTurn, *, started: float, timings: dict) -> None:
        await self.send({"type": "agent", "text": turn.text, "state": turn.state, "done": turn.done,
                         "turn": self.turn_no})
        sentences = split_sentences(turn.speech)
        tts_started = time.perf_counter()
        jobs = [asyncio.create_task(asyncio.to_thread(self.tts.synthesize, s, turn.lang)) for s in sentences]
        first_ms = None
        providers, cached = set(), 0
        for seq, job in enumerate(jobs):
            try:
                res = await job
            except TTSError as error:
                await self.send({"type": "tts_error", "message": str(error)})
                break
            if first_ms is None:
                first_ms = int((time.perf_counter() - tts_started) * 1000)
                timings["turn_ms"] = int((time.perf_counter() - started) * 1000)
            providers.add(res.provider)
            cached += int(res.cached)
            await self.send({"type": "audio", "seq": seq, "last": seq == len(jobs) - 1, "mime": res.audio.mime,
                             "b64": base64.b64encode(res.audio.data).decode("ascii")})
        timings |= {"tts_first_ms": first_ms, "tts_total_ms": int((time.perf_counter() - tts_started) * 1000),
                    "tts_provider": ",".join(sorted(providers)) or None, "tts_cached": f"{cached}/{len(jobs)}",
                    "state": turn.state}
        await self.send({"type": "timing", "turn": self.turn_no, **timings})
        self._log_latency(timings)
        if turn.done:
            await self._finish()

    async def _finish(self) -> None:
        if self.finished:
            return
        self.finished = True
        talk = time.perf_counter() - self.answered_at
        result = await asyncio.to_thread(self.channel.close_call, self.request_id, self.script, talk)
        await self.send({"type": "result", "result": result, "transcript": self.script.transcript})

    def _log_latency(self, timings: dict) -> None:
        if not self.latency_log:
            return
        self.latency_log.parent.mkdir(parents=True, exist_ok=True)
        entry = {"at": iso(now_tashkent()), "request_id": self.request_id, "turn": self.turn_no, **timings}
        with self.latency_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def demo_request(sample: dict, *, language: str | None, reuse_guest: bool, now: datetime | None = None) -> dict:
    """A fresh request from a sample: new request_id, send_at = now (the channel's clock), consent on, dry run."""
    now = parse_time(now) if now else now_tashkent()
    req = json.loads(json.dumps(sample))
    req["request_id"] = f"demo-{uuid.uuid4().hex[:12]}"
    # letters only: a guest_ref with 7+ digits would be refused as a phone number
    req["guest_ref"] = sample.get("guest_ref", "demo-guest") if reuse_guest else "demo-" + uuid.uuid4().hex[:8].translate(_NO_DIGITS)
    req["channel"] = "call"
    req["send_at"] = iso(now)
    req["consent"] = {**(req.get("consent") or {}), "call": True}
    req["dry_run"] = True
    if language:
        req["language"] = language
    offer = req.get("offer")
    if isinstance(offer, dict) and offer.get("valid_to"):
        # Keep the sample's clock times; move the dates forward until the offer is still open.
        start, end = parse_time(offer.get("valid_from")), parse_time(offer["valid_to"])
        while end <= now:
            start, end = (start + timedelta(days=1)) if start else None, end + timedelta(days=1)
        if start:
            offer["valid_from"] = iso(start)
        offer["valid_to"] = iso(end)
    return req
