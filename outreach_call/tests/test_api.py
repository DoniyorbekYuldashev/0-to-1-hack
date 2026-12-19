"""HTTP contract endpoints, the browser voice-demo WebSocket, and the STT/TTS adapters (no network)."""

from __future__ import annotations

import json

import httpx
import numpy as np
from fastapi.testclient import TestClient

from outreach_call.api import create_app
from outreach_call.voice.audio import read_wav, ulaw_decode, ulaw_encode, wav_bytes
from outreach_call.voice.stt import FallbackSTT, OwnWhisperHTTP, STTError
from outreach_call.voice.tts import Audio, FallbackTTS


class FakeSTT:
    name = "fake_stt"

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def transcribe(self, pcm16: bytes, lang: str) -> str:
        self.calls += 1
        return self.text


class BrokenSTT:
    name = "broken"

    def transcribe(self, pcm16: bytes, lang: str) -> str:
        raise STTError("down")


class FakeTTS:
    name = "fake_tts"

    def voice(self, lang: str) -> str:
        return lang

    def synthesize(self, text: str, lang: str) -> Audio:
        return Audio(wav_bytes(b"\0\0" * 160, 16000), "audio/wav")


def client_for(channel, stt=None, tts=None) -> TestClient:
    app = create_app(channel, demo_ignore_hours=True, stt=stt or FallbackSTT([]), tts=tts or FallbackTTS([]),
                     warm_tts=False)
    return TestClient(app)


def test_contract_endpoints(channel, req):
    with client_for(channel) as client:
        assert client.post("/check", json=req()).json() == {"allowed": True, "reason": None}
        assert client.post("/check", json=req(variant="control")).json()["reason"] == "control_group"
        assert client.post("/estimate", json=req()).json()["cost_uzs"] > 0
        sent = client.post("/send", json=req(simulate={"persona": "interested"})).json()
        assert sent["status"] == "completed" and sent["outcome"] == "interested"
        assert client.get("/status/r-1").json() == sent
        assert client.get("/status/nope").status_code == 404
        lines = client.get("/calls/r-1/transcript").json()["transcript"]
        assert lines[0]["role"] == "agent" and "sun'iy intellekt" in lines[0]["text"]
        assert client.post("/events", json={"event": "opt_out", "request_id": "r-1"}).json()["ok"]


def test_api_key_and_callback_secret(make_channel, req):
    channel = make_channel(api_key="k", callback_secret="s")
    with client_for(channel) as client:
        assert client.post("/check", json=req()).status_code == 401
        assert client.post("/check", json=req(), headers={"Authorization": "Bearer k"}).status_code == 200
        assert client.post("/events", json={"event": "opt_out", "guest_ref": "g"}).status_code == 403
        assert client.post("/events/s", json={"event": "opt_out", "guest_ref": "g"}).json()["ok"]


def _drain(ws, until: str) -> list[dict]:
    seen = []
    while True:
        message = json.loads(ws.receive_text())
        seen.append(message)
        if message["type"] == until:
            return seen


def test_demo_websocket_typed_call(channel):
    with client_for(channel, tts=FallbackTTS([FakeTTS()])) as client, client.websocket_connect("/demo/ws") as ws:
        ws.send_text(json.dumps({"type": "start", "sample": "uz", "ignore_hours": True}))
        first = _drain(ws, "timing")
        kinds = [m["type"] for m in first]
        assert kinds[0] == "check" and "agent" in kinds and "audio" in kinds
        assert first[0]["result"]["status"] == "answered"
        for text in ("ha", "ha buyurtma beraman"):
            ws.send_text(json.dumps({"type": "text", "text": text}))
            turn = _drain(ws, "timing")
            assert turn[-1]["turn_ms"] is not None
        ws.send_text(json.dumps({"type": "text", "text": "yo'q rahmat"}))
        end = _drain(ws, "result")
        result = end[-1]["result"]
        assert result["status"] == "completed" and result["outcome"] == "interested" and result["dry_run"]


def test_demo_websocket_audio_goes_through_stt(channel):
    stt = FakeSTT("boshqa qo'ng'iroq qilmang")
    with client_for(channel, stt=FallbackSTT([BrokenSTT(), stt])) as client, client.websocket_connect("/demo/ws") as ws:
        ws.send_text(json.dumps({"type": "start", "sample": "ru", "ignore_hours": True}))
        _drain(ws, "timing")
        ws.send_bytes(b"\0\0" * 16000)  # 1 s of 16 kHz PCM
        end = _drain(ws, "result")
        guest = next(m for m in end if m["type"] == "guest")
        assert guest["stt_provider"] == "fake_stt" and guest["stt_errors"] == ["broken: STTError"]
        assert end[-1]["result"]["outcome"] == "opt_out"
    assert stt.calls == 1


def test_demo_respects_quiet_hours_without_rehearsal_flag(channel, clock):
    clock.set("2026-12-19T20:00:00+05:00")
    with client_for(channel) as client, client.websocket_connect("/demo/ws") as ws:
        ws.send_text(json.dumps({"type": "start", "sample": "uz", "ignore_hours": False}))
        messages = _drain(ws, "result")
        assert messages[-1]["result"]["reason"] == "quiet_hours"


def test_own_whisper_http_adapter_contract():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content
        return httpx.Response(200, json={"text": " ha, eshitaman "})

    stt = OwnWhisperHTTP("http://gpu-box:9000/transcribe", token="t0k",
                         client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert stt.transcribe(b"\0\0" * 1600, "uz") == "ha, eshitaman"
    assert seen["auth"] == "Bearer t0k"
    assert b'name="language"' in seen["body"] and b"RIFF" in seen["body"]


def test_ulaw_roundtrip_and_wav():
    x = (np.sin(np.linspace(0, 40, 800)) * 12000).astype(np.int16).tobytes()
    back = np.frombuffer(ulaw_decode(ulaw_encode(x)), np.int16).astype(float)
    original = np.frombuffer(x, np.int16).astype(float)
    assert np.max(np.abs(back - original)) < 700  # u-law is lossy, ~2-3% at this level
    pcm, rate = read_wav(wav_bytes(x, 8000))
    assert pcm == x and rate == 8000


def test_tts_cache(tmp_path):
    class Counting(FakeTTS):
        calls = 0

        def synthesize(self, text, lang):
            Counting.calls += 1
            return super().synthesize(text, lang)

    tts = FallbackTTS([Counting()], cache_dir=str(tmp_path))
    first = tts.synthesize("Assalomu alaykum!", "uz")
    second = tts.synthesize("Assalomu alaykum!", "uz")
    assert not first.cached and second.cached and Counting.calls == 1


def test_demo_interview_call_shows_insight_in_all_languages(make_channel):
    replies = {
        "uz_latn": ["Ha, gapiring", "Ovqat juda kech keldi, osh sovib qolgan edi", "O'tgan oy, Chilonzor filialidan",
                    "Ha, mayli"],
        "uz_cyrl": ["Ҳа, гапиринг", "Овқат жуда кеч келди, ош совиб қолган эди", "Ўтган ой, Чилонзор филиалидан",
                    "Ҳа, майли"],
        "ru": ["Да, слушаю", "Везли очень долго, плов приехал холодный", "В прошлом месяце, филиал «Чиланзар»",
               "Да, пусть свяжутся"],
    }
    channel = make_channel()
    with client_for(channel, tts=FallbackTTS([FakeTTS()])) as client:
        config = client.get("/demo/config").json()
        assert config["samples"]["interview"]["purpose"] == "interview"
        assert config["restaurant_names"]["interview"] == "Lazzat"
        for language, lines in replies.items():
            with client.websocket_connect("/demo/ws") as ws:
                ws.send_text(json.dumps({"type": "start", "sample": "interview", "language": language,
                                         "ignore_hours": True}))
                first = _drain(ws, "timing")
                assert "Lazzat" in next(m for m in first if m["type"] == "agent")["text"]
                for text in lines[:-1]:
                    ws.send_text(json.dumps({"type": "text", "text": text}))
                    _drain(ws, "timing")
                ws.send_text(json.dumps({"type": "text", "text": lines[-1]}))
                result = _drain(ws, "result")[-1]["result"]
                assert result["purpose"] == "interview" and result["outcome"] == "interviewed"
                insight = result["insight"]
                assert insight["reason"] == "late_delivery" and insight["language"] == language
                assert insight["details"]["branch"] == "Chilonzor" and insight["wants_callback"] is True
