"""Audio helpers: WAV wrap/unwrap, resampling, u-law (telephony), MP3 -> PCM via ffmpeg."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave

import numpy as np


def wav_bytes(pcm16: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm16)
    return buf.getvalue()


def read_wav(data: bytes) -> tuple[bytes, int]:
    with wave.open(io.BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit WAV")
        frames = w.readframes(w.getnframes())
        if w.getnchannels() == 2:
            frames = np.frombuffer(frames, np.int16).reshape(-1, 2).mean(axis=1).astype(np.int16).tobytes()
        return frames, w.getframerate()


def resample(pcm16: bytes, src: int, dst: int) -> bytes:
    if src == dst or not pcm16:
        return pcm16
    x = np.frombuffer(pcm16, np.int16).astype(np.float32)
    n = int(round(len(x) * dst / src))
    y = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return np.clip(y, -32768, 32767).astype(np.int16).tobytes()


def duration_sec(pcm16: bytes, rate: int) -> float:
    return len(pcm16) / 2 / rate


def to_float32(pcm16: bytes) -> np.ndarray:
    return np.frombuffer(pcm16, np.int16).astype(np.float32) / 32768.0


# ---- G.711 u-law (Twilio Media Streams / Asterisk send 8 kHz u-law) ----

_BIAS, _CLIP = 0x84, 32635


def ulaw_decode(data: bytes) -> bytes:
    u = ~np.frombuffer(data, np.uint8)
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    sample = ((mantissa.astype(np.int32) << 3) + _BIAS) << exponent
    sample = sample - _BIAS
    return np.where(sign != 0, -sample, sample).astype(np.int16).tobytes()


def ulaw_encode(pcm16: bytes) -> bytes:
    x = np.frombuffer(pcm16, np.int16).astype(np.int32)
    sign = np.where(x < 0, 0x80, 0)
    x = np.minimum(np.abs(x), _CLIP) + _BIAS
    exponent = np.floor(np.log2(x)).astype(np.int32) - 7
    exponent = np.clip(exponent, 0, 7)
    mantissa = (x >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa) & 0xFF).astype(np.uint8).tobytes()


def mp3_to_pcm16(data: bytes, rate: int = 16000) -> bytes:
    """Decode MP3 (edge voices) to mono PCM. Needs ffmpeg on PATH."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found")
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(rate),
         "pipe:1"],
        input=data, capture_output=True, check=True,
    )
    return proc.stdout
