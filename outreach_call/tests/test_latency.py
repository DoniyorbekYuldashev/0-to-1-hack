"""Latency features of the voice demo: per-question end-of-speech wait, speculative STT at the first pause
("peek"), the yes/no fast path, phone-line audio and the per-call p50/p95 summary (fake STT/TTS, no network)."""

from __future__ import annotations

import base64
import json

import numpy as np
from test_api import FakeSTT, FakeTTS, _drain, client_for

from outreach_call.voice.session import EOS_MS, latency_summary, percentile, to_phone_audio
from outreach_call.voice.stt import FallbackSTT
from outreach_call.voice.tts import FallbackTTS

SECOND = b"\0\0" * 16000  # 1 s of 16 kHz PCM16


def _b64(pcm: bytes) -> str:
    return base64.b64encode(pcm).decode("ascii")


def _start(ws, sample: str = "uz") -> list[dict]:
    ws.send_text(json.dumps({"type": "start", "sample": sample, "ignore_hours": True}))
    return _drain(ws, "timing")


def test_agent_turn_carries_end_of_speech_wait(channel):
    with client_for(channel, tts=FallbackTTS([FakeTTS()])) as client, client.websocket_connect("/demo/ws") as ws:
        agent = next(m for m in _start(ws) if m["type"] == "agent")
        assert agent["eos_ms"] == EOS_MS[agent["state"]]
        assert agent["short_ok"] is (agent["eos_ms"] <= 650)


def test_short_yes_takes_fast_path_and_reuses_peek_stt(channel):
    stt = FakeSTT("ha")
    with client_for(channel, stt=FallbackSTT([stt]), tts=FallbackTTS([FakeTTS()])) as client, \
            client.websocket_connect("/demo/ws") as ws:
        _start(ws)
        ws.send_text(json.dumps({"type": "peek", "id": 1, "b64": _b64(SECOND)}))
        ws.send_text(json.dumps({"type": "final_peek", "id": 1, "fast": True}))
        turn = _drain(ws, "timing")
        kinds = [m["type"] for m in turn]
        assert kinds.index("fast_ok") < kinds.index("guest")
        guest = next(m for m in turn if m["type"] == "guest")
        assert guest["speculative"] and guest["fast_path"] and guest["stt_wait_ms"] >= 0
        assert turn[-1]["turn_ms"] is not None and turn[-1]["intent"] == "yes"
    assert stt.calls == 1  # the final turn did not transcribe the audio a second time


def test_long_answer_gets_no_fast_path(channel):
    stt = FakeSTT("ha lekin hozir juda bandman keyinroq gaplashamiz")
    with client_for(channel, stt=FallbackSTT([stt]), tts=FallbackTTS([FakeTTS()])) as client, \
            client.websocket_connect("/demo/ws") as ws:
        _start(ws)
        ws.send_text(json.dumps({"type": "peek", "id": 1, "b64": _b64(SECOND)}))
        ws.send_text(json.dumps({"type": "final_peek", "id": 1}))
        turn = _drain(ws, "timing")
        assert "fast_ok" not in [m["type"] for m in turn]
        assert next(m for m in turn if m["type"] == "guest")["fast_path"] is False


def test_guest_kept_talking_after_peek_whole_utterance_wins(channel):
    stt = FakeSTT("ha")
    with client_for(channel, stt=FallbackSTT([stt]), tts=FallbackTTS([FakeTTS()])) as client, \
            client.websocket_connect("/demo/ws") as ws:
        _start(ws)
        ws.send_text(json.dumps({"type": "peek", "id": 1, "b64": _b64(SECOND)}))
        ws.send_bytes(SECOND * 2)  # speech resumed: the browser sends the full audio instead of final_peek
        turn = _drain(ws, "timing")
        guest = next(m for m in turn if m["type"] == "guest")
        assert not guest.get("speculative")


def test_lost_peek_asks_to_repeat(channel):
    with client_for(channel, tts=FallbackTTS([FakeTTS()])) as client, client.websocket_connect("/demo/ws") as ws:
        _start(ws)
        ws.send_text(json.dumps({"type": "final_peek", "id": 7}))
        assert _drain(ws, "stt_error")[-1]["message"]


def test_call_ends_with_latency_summary(channel, tmp_path):
    with client_for(channel, tts=FallbackTTS([FakeTTS()])) as client, client.websocket_connect("/demo/ws") as ws:
        _start(ws)
        for text, heard in (("ha", 640), ("ha buyurtma beraman", 900)):
            ws.send_text(json.dumps({"type": "text", "text": text}))
            turn = _drain(ws, "timing")
            ws.send_text(json.dumps({"type": "heard", "turn": turn[-1]["turn"], "ms": heard}))
        ws.send_text(json.dumps({"type": "heard", "turn": 9, "ms": 999999}))  # nonsense is ignored
        ws.send_text(json.dumps({"type": "text", "text": "yo'q rahmat"}))
        end = _drain(ws, "result")
        latency = next(m for m in end if m["type"] == "latency")
        assert latency["heard_ms"] == {"n": 2, "p50": 640, "p95": 900, "max": 900}
        assert latency["server_turn_ms"]["n"] == 3 and latency["server_turn_ms"]["p50"] is not None
    log = tmp_path / "latency.jsonl"
    if log.exists():  # the demo writes it next to the database
        assert any("summary" in json.loads(line) for line in log.read_text(encoding="utf-8").splitlines())


def test_percentile_is_nearest_rank():
    assert percentile([], 50) is None
    assert percentile([5], 95) == 5
    assert percentile(list(range(1, 101)), 50) == 50
    assert percentile(list(range(1, 101)), 95) == 95
    assert latency_summary([300, 100, 200]) == {"n": 3, "p50": 200, "p95": 300, "max": 300}


def test_phone_audio_keeps_length_and_drops_high_band():
    t = np.arange(16000) / 16000
    low = (np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2").tobytes()
    high = (np.sin(2 * np.pi * 6000 * t) * 8000).astype("<i2").tobytes()
    out_low, out_high = to_phone_audio(low), to_phone_audio(high)
    assert abs(len(out_low) - len(low)) <= 4
    energy = lambda pcm: float(np.abs(np.frombuffer(pcm, "<i2").astype(float)).mean())  # noqa: E731
    assert energy(out_low) > 0.5 * energy(low)  # speech band survives the phone line
    assert energy(out_high) < 0.3 * energy(high)  # 6 kHz is above the 4 kHz phone band


def test_latency_tool_measures_typed_calls(tmp_path):
    from outreach_call.config import Settings
    from outreach_call.latency import read_log, run_typed_calls, summarize

    settings = Settings(llm_mode="off", insight_llm="off", db_path=str(tmp_path / "call.sqlite3"))
    timings = run_typed_calls(settings, calls=2, sample="interview", language="ru", tts_mode="silent", use_llm=False)
    assert len(timings) == 8 and {t["call"] for t in timings} == {1, 2}
    summary = summarize(timings)
    assert summary["turn_ms"]["n"] == 8 and summary["turn_ms"]["p95"] < 500
    assert summary["stt_ms"]["n"] == 0  # typed turns have no recognition step
    assert read_log(tmp_path / "missing.jsonl") == []


def test_demo_files_are_never_served_stale(channel):
    with client_for(channel) as client:
        assert client.get("/demo/static/demo.js").headers["cache-control"] == "no-cache"
        assert client.get("/demo").headers["cache-control"] == "no-cache"
