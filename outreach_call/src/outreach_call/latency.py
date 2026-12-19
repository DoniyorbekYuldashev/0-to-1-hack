"""Reply latency: summarize the voice demo's latency log, or measure typed calls end to end.

`refill-call latency` reads data/latency.jsonl (written by the browser demo) and prints p50/p95 per stage.
`refill-call latency --run 3` plays three typed calls through the real WebSocket app (throwaway database, no
phone numbers, dry-run) and times every reply from "guest finished" to "first AI audio ready" on the server.
With --tts silent no voice provider is called, so it measures script + NLU only; otherwise the configured
TTS chain and its disk cache are used (the first call fills the cache, later calls show the cached path).
"""

from __future__ import annotations

import dataclasses
import json
import tempfile
from pathlib import Path

from .voice.session import latency_summary

STAGES = (
    ("heard_ms", "end of guest speech -> AI audio playing (browser)"),
    ("turn_ms", "guest done -> first AI audio ready (server)"),
    ("stt_ms", "speech recognition"),
    ("stt_wait_ms", "STT left to wait at turn end (speculative)"),
    ("nlu_ms", "understanding (keywords / Claude)"),
    ("tts_first_ms", "first sentence of AI voice"),
)

# Typed guest replies per sample: enough to walk each script to its end.
REPLIES = {
    "interview": {
        "uz_latn": ["Ha, gapiring", "Ovqat juda kech keldi, osh sovib qolgan edi", "O'tgan oy, Chilonzor filialidan",
                    "Ha, mayli"],
        "uz_cyrl": ["Ҳа, гапиринг", "Овқат жуда кеч келди, ош совиб қолган эди", "Ўтган ой, Чилонзор филиалидан",
                    "Ҳа, майли"],
        "ru": ["Да, слушаю", "Везли очень долго, плов приехал холодный", "В прошлом месяце, филиал «Чиланзар»",
               "Да, пусть свяжутся"],
    },
    "offer": {
        "uz_latn": ["ha", "ha buyurtma beraman", "yo'q rahmat"],
        "uz_cyrl": ["ҳа", "ҳа буюртма бераман", "йўқ раҳмат"],
        "ru": ["да", "да, закажу", "нет, спасибо"],
    },
}


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def summarize(rows: list[dict]) -> dict:
    turns = [r for r in rows if "summary" not in r]
    def counted(r: dict, key: str) -> bool:
        if not isinstance(r.get(key), (int, float)):
            return False
        return key != "stt_ms" or r.get("speech_sec") is not None  # typed turns have no recognition step

    out = {key: latency_summary([int(r[key]) for r in turns if counted(r, key)]) for key, _ in STAGES}
    out["speculative_turns"] = sum(1 for r in turns if r.get("speculative"))
    out["fast_path_turns"] = sum(1 for r in turns if r.get("fast_path"))
    out["cached_tts_turns"] = sum(1 for r in turns if str(r.get("tts_cached", "")).split("/")[0] not in ("", "0"))
    return out


def print_summary(summary: dict, title: str) -> None:
    print(title)
    print(f"  {'stage':48s} {'n':>4s} {'p50':>7s} {'p95':>7s} {'max':>7s}")
    for key, label in STAGES:
        s = summary[key]
        if not s["n"]:
            continue
        print(f"  {label:48s} {s['n']:4d} {s['p50']:5d}ms {s['p95']:5d}ms {s['max']:5d}ms")
    print(f"  speculative STT turns: {summary['speculative_turns']}, fast-path turns: {summary['fast_path_turns']}, "
          f"turns with cached voice: {summary['cached_tts_turns']}")


class SilentTTS:
    """Returns 10 ms of silence: times the script and NLU without any voice provider."""
    name = "silent"

    def voice(self, lang: str) -> str:
        return lang

    def synthesize(self, text: str, lang: str):
        from .voice.audio import wav_bytes
        from .voice.tts import Audio

        return Audio(wav_bytes(b"\0\0" * 160, 16000), "audio/wav")


def run_typed_calls(settings, *, calls: int, sample: str, language: str | None, tts_mode: str,
                    use_llm: bool) -> list[dict]:
    """Play `calls` typed demo calls through the WebSocket app and return every turn's timing message."""
    from fastapi.testclient import TestClient

    from .api import create_app
    from .channel import CallChannel
    from .store import Store
    from .voice.stt import FallbackSTT
    from .voice.tts import FallbackTTS, make_tts

    real_data = Path(settings.db_path).parent
    tmp = Path(tempfile.mkdtemp(prefix="refill-latency-"))
    run_settings = dataclasses.replace(settings, db_path=str(tmp / "call.sqlite3"), insight_llm="off",
                                       llm_mode=settings.llm_mode if use_llm else "off")
    channel = CallChannel(run_settings, store=Store(":memory:"))
    tts = FallbackTTS([SilentTTS()]) if tts_mode == "silent" else make_tts(run_settings,
                                                                          cache_dir=str(real_data / "tts_cache"))
    app = create_app(channel, demo_ignore_hours=True, stt=FallbackSTT([]), tts=tts, warm_tts=False)
    timings: list[dict] = []

    def drain(ws, until: str) -> list[dict]:
        seen = []
        while True:
            message = json.loads(ws.receive_text())
            seen.append(message)
            if message["type"] in (until, "result"):
                return seen

    with TestClient(app) as client:
        config = client.get("/demo/config").json()
        req = config["samples"].get(sample) or next(iter(config["samples"].values()))
        lang = language or req.get("language", "uz_latn")
        kind = "interview" if req.get("purpose") == "interview" else "offer"
        replies = REPLIES[kind].get(lang) or REPLIES[kind]["uz_latn"]
        for n in range(calls):
            with client.websocket_connect("/demo/ws") as ws:
                ws.send_text(json.dumps({"type": "start", "sample": sample, "language": lang, "ignore_hours": True}))
                first = drain(ws, "timing")
                if first[-1]["type"] == "result":
                    raise SystemExit(f"call not opened: {first[-1]['result'].get('reason')}")
                for text in replies:
                    ws.send_text(json.dumps({"type": "text", "text": text}))
                    turn = drain(ws, "timing")
                    timings += [dict(m, call=n + 1) for m in turn if m["type"] == "timing"]
                    if turn[-1]["type"] == "result":
                        break
                else:
                    ws.send_text(json.dumps({"type": "hangup"}))
    return timings
