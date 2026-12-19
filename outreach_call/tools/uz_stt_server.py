# /// script
# requires-python = ">=3.10"
# dependencies = ["faster-whisper>=1.1", "fastapi>=0.115", "uvicorn>=0.30", "python-multipart>=0.0.9", "numpy"]
# ///
"""Reference speech-to-text server for the user's own Uzbek Whisper fine-tune (runs on the GPU server).

This is the endpoint `UZ_STT_URL` points at. It serves a CTranslate2 conversion of the fine-tuned Whisper
(Hugging Face format -> CTranslate2, once):

    ct2-transformers-converter --model /path/to/hf_finetune --output_dir /path/to/ct2_model \
        --quantization float16 --copy_files tokenizer.json preprocessor_config.json

Run on the GPU box (uv reads the dependencies above):

    UZ_STT_MODEL_PATH=/path/to/ct2_model UZ_STT_TOKEN=some-secret uv run tools/uz_stt_server.py --port 9000

Contract (what outreach_call's OwnWhisperHTTP sends):
    POST /transcribe   multipart: file=<16 kHz mono WAV>, language=uz|ru   header: Authorization: Bearer <token>
    -> {"text": "...", "language": "uz", "audio_sec": 1.8, "processing_ms": 120}
"""

from __future__ import annotations

import argparse
import hmac
import io
import os
import time
import wave

import numpy as np
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from faster_whisper import WhisperModel

MODEL_PATH = os.environ.get("UZ_STT_MODEL_PATH", "")
TOKEN = os.environ.get("UZ_STT_TOKEN", "")
DEVICE = os.environ.get("UZ_STT_DEVICE", "cuda")
COMPUTE_TYPE = os.environ.get("UZ_STT_COMPUTE_TYPE", "float16" if DEVICE == "cuda" else "int8")
BEAM_SIZE = int(os.environ.get("UZ_STT_BEAM_SIZE", "1"))  # 1 = greedy, lowest latency for short phone turns
FORCE_LANGUAGE = os.environ.get("UZ_STT_FORCE_LANGUAGE", "")  # e.g. "uz" to ignore the requested language

app = FastAPI(title="Uzbek STT (own Whisper fine-tune)")
model: WhisperModel | None = None


def load() -> WhisperModel:
    global model
    if model is None:
        if not MODEL_PATH:
            raise RuntimeError("set UZ_STT_MODEL_PATH to the CTranslate2 model folder")
        model = WhisperModel(MODEL_PATH, device=DEVICE, compute_type=COMPUTE_TYPE)
        model.transcribe(np.zeros(16000, np.float32), language="uz")  # warm up kernels
    return model


def decode(data: bytes) -> np.ndarray:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getsampwidth() == 2 and w.getframerate() == 16000:
                pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16)
                if w.getnchannels() == 2:
                    pcm = pcm.reshape(-1, 2).mean(axis=1)
                return pcm.astype(np.float32) / 32768.0
    except wave.Error:
        pass
    from faster_whisper import decode_audio  # other formats / rates (uses PyAV)

    return decode_audio(io.BytesIO(data), sampling_rate=16000)


@app.get("/health")
def health() -> dict:
    return {"model": os.path.basename(MODEL_PATH.rstrip("/\\")), "device": DEVICE, "compute_type": COMPUTE_TYPE,
            "loaded": model is not None}


@app.post("/transcribe")
def transcribe(file: UploadFile = File(...), language: str = Form("uz"),
               authorization: str = Header(default="")) -> dict:
    if TOKEN and not hmac.compare_digest(authorization.encode(), f"Bearer {TOKEN}".encode()):
        raise HTTPException(401, "missing or wrong token")
    audio = decode(file.file.read())
    lang = FORCE_LANGUAGE or (language if language in ("uz", "ru") else "uz")
    started = time.perf_counter()
    segments, _ = load().transcribe(
        audio,
        language=lang,
        beam_size=BEAM_SIZE,
        vad_filter=True,
        condition_on_previous_text=False,  # the fine-tune can repeat itself on long audio
        without_timestamps=True,
    )
    text = " ".join(s.text.strip() for s in segments).strip()
    return {"text": text, "language": lang, "audio_sec": round(len(audio) / 16000, 2),
            "processing_ms": int((time.perf_counter() - started) * 1000)}


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9000)
    args = parser.parse_args()
    load()
    uvicorn.run(app, host=args.host, port=args.port)
