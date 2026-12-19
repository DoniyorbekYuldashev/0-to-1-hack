"""Audio-loop bench pieces with fake STT/TTS (no network)."""

from __future__ import annotations

import numpy as np

from outreach_call.voice.audio import wav_bytes
from outreach_call.voice.stt import STTError, STTResult
from outreach_call.voice.tts import Audio
from outreach_call.werbench import Clip, add_noise, cer, clips_from_dir, guest_lines, run_bench, wer


def test_error_rates_use_quote_normalisation():
    assert wer("Ovqat juda kech keldi.", "ovqat juda kech keldi") == 0
    assert wer("Ovqat juda kech keldi", "Овқат жуда кеч келди") == 0  # script does not count as an error
    assert wer("ovqat juda kech keldi", "ovqat kech keldi") == 0.25
    assert 0 < cer("курьер грубый", "курьер грубо") < 0.3


def test_noise_has_the_requested_snr():
    t = np.arange(16000) / 16000
    pcm = (np.sin(2 * np.pi * 300 * t) * 6000).astype("<i2").tobytes()
    noisy = np.frombuffer(add_noise(pcm, 10.0), np.int16).astype(float)
    clean = np.frombuffer(pcm, np.int16).astype(float)
    snr = 10 * np.log10(np.mean(clean ** 2) / np.mean((noisy - clean) ** 2))
    assert 9 < snr < 11 and add_noise(pcm, None) == pcm


class EchoSTT:
    """Returns the reference text, dropping the word 'kech' (so the late-delivery reason may get lost)."""
    names = ["echo"]

    def __init__(self, refs: dict[int, str]) -> None:
        self.refs = refs

    def transcribe(self, pcm16: bytes, lang: str) -> STTResult:
        text = self.refs[len(pcm16)]
        if "fail" in text:
            raise STTError("down")
        return STTResult(text.replace("kech ", ""), "echo", 120)


def test_bench_scores_wer_and_reason_kept(tmp_path):
    texts = ["Ovqat juda kech keldi, sovib qolgan edi", "Kuryer juda qo'pol gapirdi", "fail please"]
    clips = [Clip(f"uz_{i}", "uz", t, b"\0\0" * (16000 + 400 * i)) for i, t in enumerate(texts)]
    stt = EchoSTT({len(c.pcm16): c.text for c in clips})  # phone=False keeps the length as the key
    report = run_bench(stt, clips, snr_db=None, phone=False)
    s = report["summary"]
    assert s["clips"] == 3 and s["failed"] == 1 and s["uz"]["n"] == 2
    assert s["uz"]["reason_kept"] == 1.0  # "sovib qolgan" still says late delivery
    assert 0 < s["uz"]["wer"] < 0.2 and s["uz"]["stt_ms"]["p50"] == 120


def test_recordings_folder_and_synthetic_lines(tmp_path):
    (tmp_path / "ru_01.wav").write_bytes(wav_bytes(b"\0\0" * 8000, 8000))
    (tmp_path / "ru_01.txt").write_text("Курьер нагрубил", encoding="utf-8")
    (tmp_path / "uz_02.wav").write_bytes(wav_bytes(b"\0\0" * 160, 16000))  # no transcript: skipped
    clips = clips_from_dir(tmp_path)
    assert [(c.name, c.lang, c.text) for c in clips] == [("ru_01", "ru", "Курьер нагрубил")]
    assert len(clips[0].pcm16) == 2 * 16000  # resampled to 16 kHz
    lines = guest_lines(("uz", "ru"))
    assert len(lines) == 20 and {lang for _, lang, _ in lines} == {"uz", "ru"}
    assert isinstance(Audio(b"", "audio/wav"), Audio)
