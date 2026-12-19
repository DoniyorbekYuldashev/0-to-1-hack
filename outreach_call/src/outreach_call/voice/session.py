"""One voice call in the browser demo: utterance audio in -> STT -> script/NLU -> TTS audio out, with timings.

Transport-agnostic: `send` is any async callable taking a JSON-able dict, so a phone media stream (Twilio /
Asterisk WebSocket) can drive the same session later.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from ..channel import CallChannel
from ..dialog.nlu import KeywordNLU
from ..dialog.script import AgentTurn, CallScript
from ..privacy import scrub
from ..timeutil import iso, now_tashkent, parse_time
from .audio import duration_sec, resample, ulaw_decode, ulaw_encode
from .prewarm import request_lines, split_sentences, warm
from .stt import RATE, FallbackSTT, STTError
from .tts import FallbackTTS, TTSError

log = logging.getLogger("outreach_call.voice")

Send = Callable[[dict], Awaitable[None]]
_NO_DIGITS = str.maketrans("0123456789", "ghijklmnop")


# How long the guest must be quiet before their turn ends, per script state (ms): short after yes/no questions,
# longer after the open "why" question, where people pause to think. The browser applies it per turn.
EOS_MS = {"greet": 450, "ask_callback": 450, "confirm": 450, "offer": 650, "after_objection": 650,
          "probe": 800, "ask_why": 900}
DEFAULT_EOS_MS = 750
# States where a short, clear yes/no/opt-out/later reply may end the turn at the first pause (fast path).
SHORT_ANSWER_STATES = {"greet", "ask_callback", "confirm", "offer", "after_objection"}
FAST_INTENTS = {"yes", "no", "opt_out", "busy_later"}


def phone_band(pcm16: bytes, rate: int = RATE, low: float = 300.0, high: float = 3400.0) -> bytes:
    """Keep only the 300-3400 Hz telephone band (FFT mask), as the line's codec filter does before 8 kHz sampling."""
    x = np.frombuffer(pcm16, np.int16).astype(np.float32)
    if len(x) < 2:
        return pcm16
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / rate)
    spectrum[(freqs < low) | (freqs > high)] = 0
    return np.clip(np.fft.irfft(spectrum, len(x)), -32768, 32767).astype(np.int16).tobytes()


def to_phone_audio(pcm16: bytes) -> bytes:
    """16 kHz PCM -> telephone band -> 8 kHz G.711 u-law -> 16 kHz PCM: what a phone line does to the guest's voice."""
    narrow = resample(phone_band(pcm16), RATE, 8000)
    return resample(ulaw_decode(ulaw_encode(narrow)), 8000, RATE)


def percentile(values: list[int], q: float) -> int | None:
    """Nearest-rank percentile (q in 0..100)."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(q / 100 * len(ordered)) - 1))]


def latency_summary(values: list[int]) -> dict:
    return {"n": len(values), "p50": percentile(values, 50), "p95": percentile(values, 95),
            "max": max(values) if values else None}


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
        self.state = ""  # the state the script waits in (the question just asked)
        self.peeks: dict[int, tuple[asyncio.Task, float]] = {}
        self.keywords = KeywordNLU()
        self.server_turns: list[int] = []
        self.heard: list[int] = []
        self.phone_audio = bool(getattr(channel.settings, "demo_phone_audio", False))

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
        # Pre-render every line of this call (restaurant name, language) in the background: later turns play from
        # the cache. Lines already cached return at once.
        if self.tts.providers:
            jobs = await asyncio.to_thread(request_lines, self.channel, req)
            asyncio.get_running_loop().run_in_executor(None, warm, self.tts, jobs, 2)
        await self._speak(script.start(), started=time.perf_counter(), timings={})

    async def on_audio(self, pcm16: bytes) -> None:
        if not self._live():
            return
        received = time.perf_counter()
        seconds = duration_sec(pcm16, RATE)
        try:
            res = await asyncio.to_thread(self._transcribe, pcm16)
        except STTError as error:
            await self.send({"type": "stt_error", "message": str(error)})
            return
        await self._hear(res.text, received, {"stt_ms": res.ms, "stt_provider": res.provider,
                                              "speech_sec": round(seconds, 2), "stt_errors": res.errors,
                                              "phone_audio": self.phone_audio})

    def _transcribe(self, pcm16: bytes):
        return self.stt.transcribe(to_phone_audio(pcm16) if self.phone_audio else pcm16, self.script.ctx.lang)

    def on_peek(self, peek_id: int, pcm16: bytes) -> None:
        """Audio up to the guest's first pause: start STT now, while the end-of-speech wait is still running.
        If the guest goes on talking, the browser sends the whole utterance later and this result is dropped."""
        if not self._live() or not pcm16:
            return
        for old in [k for k in self.peeks if k < peek_id]:
            self.peeks.pop(old)[0].cancel()
        self.peeks[peek_id] = (asyncio.create_task(self._peek(peek_id, pcm16)), duration_sec(pcm16, RATE))

    async def _peek(self, peek_id: int, pcm16: bytes):
        res = await asyncio.to_thread(self._transcribe, pcm16)
        if self._fast_ok(res.text):  # a short, clear answer: the turn may end now instead of after the full wait
            await self.send({"type": "fast_ok", "id": peek_id})
        return res

    def _fast_ok(self, text: str) -> bool:
        words = (text or "").split()
        if self.state not in SHORT_ANSWER_STATES or not words or len(words) > 3:
            return False
        u = self.keywords.understand(text, self.state)
        return u.intent in FAST_INTENTS and u.confident

    async def on_final_peek(self, peek_id: int, *, fast: bool = False) -> None:
        """The turn ended and the guest said nothing new since peek `peek_id`: use its (maybe finished) STT."""
        if not self._live():
            return
        entry = self.peeks.pop(peek_id, None)
        for task, _ in self.peeks.values():
            task.cancel()
        self.peeks.clear()
        if entry is None:
            await self.send({"type": "stt_error", "message": "speculative audio was lost, please repeat"})
            return
        task, seconds = entry
        received = time.perf_counter()
        try:
            res = await task
        except (STTError, asyncio.CancelledError) as error:
            await self.send({"type": "stt_error", "message": str(error) or "speech recognition failed"})
            return
        wait_ms = int((time.perf_counter() - received) * 1000)
        await self._hear(res.text, received, {"stt_ms": res.ms, "stt_provider": res.provider,
                                              "speech_sec": round(seconds, 2), "stt_errors": res.errors,
                                              "speculative": True, "stt_wait_ms": wait_ms, "fast_path": fast,
                                              "phone_audio": self.phone_audio})

    def on_heard(self, turn: int, ms: int) -> None:
        """The browser's measurement: end of the guest's speech -> first AI audio playing (mouth-to-ear)."""
        if ms <= 0 or ms > 60000:
            return
        self.heard.append(ms)
        self._log_latency({"heard_ms": ms}, turn=turn)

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
        self.state = turn.state
        await self.send({"type": "agent", "text": turn.text, "state": turn.state, "done": turn.done,
                         "turn": self.turn_no, "eos_ms": EOS_MS.get(turn.state, DEFAULT_EOS_MS),
                         "short_ok": turn.state in SHORT_ANSWER_STATES})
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
        if timings.get("turn_ms") is not None and timings.get("stt_provider") not in (None, "silence"):
            self.server_turns.append(timings["turn_ms"])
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
        summary = {"server_turn_ms": latency_summary(self.server_turns), "heard_ms": latency_summary(self.heard)}
        await self.send({"type": "latency", **summary})
        self._log_latency({"summary": summary})
        await self.send({"type": "result", "result": result, "transcript": self.script.transcript})

    def _log_latency(self, timings: dict, *, turn: int | None = None) -> None:
        if not self.latency_log:
            return
        self.latency_log.parent.mkdir(parents=True, exist_ok=True)
        entry = {"at": iso(now_tashkent()), "request_id": self.request_id,
                 "turn": self.turn_no if turn is None else turn, **timings}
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
