"""Audio-loop accuracy bench: does what the guest says survive the phone line and speech recognition?

Each clip goes: guest speech -> telephone band + 8 kHz u-law -> noise at a set SNR -> STT. It scores word and
character error rate (after the same normalisation the quote check uses), STT latency, and, the number that
matters for the report, whether the keyword reason found in the transcript equals the one in the reference text.

Clips come from your own recordings (--wav-dir: name.wav + name.txt, file names starting uz_ or ru_; the honest
test) or, without them, from the configured TTS reading the simulated guests' answers (a synthetic voice is easier
than a real one, so treat that number as an upper bound). Needs a configured STT provider (UZ_STT_URL or an
ElevenLabs / Azure key); nothing runs without one.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .dialog.grounding import match_form
from .dialog.insight import REASONS, guess_reason
from .dialog.interview_sim import WHY
from .voice.audio import mp3_to_pcm16, read_wav, resample
from .voice.session import latency_summary, to_phone_audio
from .voice.stt import RATE, STTError


@dataclass
class Clip:
    name: str
    lang: str  # uz | ru
    text: str  # what was said
    pcm16: bytes  # 16 kHz mono


def _edits(ref: list, hyp: list) -> int:
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[-1]


def wer(ref: str, hyp: str) -> float:
    r, h = match_form(ref).split(), match_form(hyp).split()
    return _edits(r, h) / max(1, len(r))


def cer(ref: str, hyp: str) -> float:
    r, h = match_form(ref).replace(" ", ""), match_form(hyp).replace(" ", "")
    return _edits(list(r), list(h)) / max(1, len(r))


def add_noise(pcm16: bytes, snr_db: float | None, seed: int = 0) -> bytes:
    """White noise at `snr_db` dB below the speech power (None: no noise)."""
    if snr_db is None or not pcm16:
        return pcm16
    x = np.frombuffer(pcm16, np.int16).astype(np.float64)
    power = float(np.mean(x ** 2)) or 1.0
    noise = np.random.default_rng(seed).normal(0.0, np.sqrt(power / 10 ** (snr_db / 10)), len(x))
    return np.clip(x + noise, -32768, 32767).astype(np.int16).tobytes()


def to_pcm16(audio) -> bytes:
    if audio.mime == "audio/mpeg":
        return mp3_to_pcm16(audio.data, RATE)
    pcm, rate = read_wav(audio.data)
    return resample(pcm, rate, RATE)


def clips_from_dir(folder: Path) -> list[Clip]:
    clips = []
    for wav in sorted(folder.glob("*.wav")):
        txt = wav.with_suffix(".txt")
        if not txt.exists():
            continue
        pcm, rate = read_wav(wav.read_bytes())
        lang = "ru" if wav.stem.lower().startswith("ru") else "uz"
        clips.append(Clip(wav.stem, lang, txt.read_text(encoding="utf-8").strip(), resample(pcm, rate, RATE)))
    return clips


def guest_lines(langs: tuple[str, ...] = ("uz", "ru"), per_reason: int = 1) -> list[tuple[str, str, str]]:
    """(name, lang, text): the simulated guests' answers to "why did you stop ordering?"."""
    return [(f"{lang}_{reason}_{i}", lang, text) for lang in langs for reason in REASONS
            for i, text in enumerate(WHY[reason][lang][:per_reason])]


def clips_from_tts(tts, lines: list[tuple[str, str, str]]) -> list[Clip]:
    clips = []
    for name, lang, text in lines:
        clips.append(Clip(name, lang, text, to_pcm16(tts.synthesize(text, lang).audio)))
    return clips


def run_bench(stt, clips: list[Clip], *, snr_db: float | None = 15.0, phone: bool = True) -> dict:
    rows = []
    for n, clip in enumerate(clips):
        audio = add_noise(to_phone_audio(clip.pcm16) if phone else clip.pcm16, snr_db, seed=n)
        try:
            res = stt.transcribe(audio, clip.lang)
        except STTError as error:
            rows.append({"name": clip.name, "lang": clip.lang, "ref": clip.text, "hyp": None, "error": str(error)})
            continue
        ref_reason, hyp_reason = guess_reason(clip.text)[0], guess_reason(res.text)[0]
        rows.append({"name": clip.name, "lang": clip.lang, "ref": clip.text, "hyp": res.text, "provider": res.provider,
                     "stt_ms": res.ms, "wer": wer(clip.text, res.text), "cer": cer(clip.text, res.text),
                     "reason_kept": ref_reason == hyp_reason, "ref_reason": ref_reason, "hyp_reason": hyp_reason})
    done = [r for r in rows if r.get("hyp") is not None]
    summary: dict = {"clips": len(rows), "failed": len(rows) - len(done), "snr_db": snr_db, "phone": phone}
    for lang in sorted({r["lang"] for r in done}):
        part = [r for r in done if r["lang"] == lang]
        words = sum(len(match_form(r["ref"]).split()) for r in part)
        summary[lang] = {
            "n": len(part),
            "wer": round(sum(r["wer"] * len(match_form(r["ref"]).split()) for r in part) / max(1, words), 3),
            "cer": round(sum(r["cer"] for r in part) / len(part), 3),
            "reason_kept": round(sum(r["reason_kept"] for r in part) / len(part), 3),
            "stt_ms": latency_summary([r["stt_ms"] for r in part]),
        }
    return {"summary": summary, "rows": rows}


def print_bench(report: dict) -> None:
    s = report["summary"]
    noise = f"SNR {s['snr_db']} dB" if s["snr_db"] is not None else "no noise"
    print(f"Audio loop: {s['clips']} clips, {'phone line' if s['phone'] else 'clean 16 kHz'}, {noise}, "
          f"{s['failed']} failed")
    for lang in ("uz", "ru"):
        if lang in s:
            p = s[lang]
            print(f"  {lang}: WER {p['wer']:.1%}  CER {p['cer']:.1%}  reason kept {p['reason_kept']:.0%}  "
                  f"STT p50 {p['stt_ms']['p50']} ms p95 {p['stt_ms']['p95']} ms  (n={p['n']})")
    for r in report["rows"]:
        if r.get("hyp") is None:
            print(f"  FAILED {r['name']}: {r['error']}")
        elif not r["reason_kept"] or r["wer"] > 0.3:
            print(f"  {r['name']}: WER {r['wer']:.0%} reason {r['ref_reason']} -> {r['hyp_reason']}\n"
                  f"      said:  {r['ref']}\n      heard: {r['hyp']}")
