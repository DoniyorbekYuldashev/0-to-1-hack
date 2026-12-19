"""Speech-to-text. Primary: the user's own Uzbek Whisper fine-tune (HTTP endpoint on his GPU server, or a local
CTranslate2 folder). Fallbacks: ElevenLabs Scribe, Azure Speech. Order comes from CALL_STT_PROVIDERS.

Every provider takes 16 kHz mono PCM16 and a language ("uz" | "ru") and returns plain text.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from .audio import to_float32, wav_bytes

log = logging.getLogger("outreach_call.stt")
RATE = 16000


class STTError(RuntimeError):
    pass


class STT(Protocol):
    name: str

    def transcribe(self, pcm16: bytes, lang: str) -> str: ...


@dataclass
class STTResult:
    text: str
    provider: str
    ms: int
    errors: list[str] = field(default_factory=list)


class OwnWhisperHTTP:
    """The user's fine-tuned Whisper behind UZ_STT_URL (reference server: tools/uz_stt_server.py).

    Request: multipart POST, field `file` = 16 kHz mono WAV, field `language` = "uz" | "ru".
    Response: JSON {"text": "..."}.
    """

    name = "own"

    def __init__(self, url: str, token: str = "", timeout: float = 8.0, client: httpx.Client | None = None) -> None:
        self.url = url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.client = client or httpx.Client(timeout=timeout)

    def transcribe(self, pcm16: bytes, lang: str) -> str:
        response = self.client.post(
            self.url,
            headers=self.headers,
            files={"file": ("speech.wav", wav_bytes(pcm16, RATE), "audio/wav")},
            data={"language": lang},
        )
        if response.status_code != 200:
            raise STTError(f"own STT HTTP {response.status_code}")
        return str(response.json().get("text", "")).strip()


class LocalFasterWhisper:
    """Same model, loaded in-process from UZ_STT_MODEL_PATH (CTranslate2). CPU int8: slow, last resort."""

    name = "own_local"

    def __init__(self, model_path: str) -> None:
        self.model_path = model_path
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel  # optional extra: local-stt

                self._model = WhisperModel(self.model_path, device="cpu", compute_type="int8")
        return self._model

    def transcribe(self, pcm16: bytes, lang: str) -> str:
        segments, _ = self._load().transcribe(
            to_float32(pcm16), language=lang, beam_size=1, vad_filter=True,
            condition_on_previous_text=False, without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments).strip()


class ElevenLabsSTT:
    name = "elevenlabs"
    URL = "https://api.elevenlabs.io/v1/speech-to-text"
    CODES = {"uz": "uzb", "ru": "rus"}

    def __init__(self, api_key: str, model: str = "scribe_v2", timeout: float = 8.0) -> None:
        self.headers = {"xi-api-key": api_key}
        self.model = model
        self.client = httpx.Client(timeout=timeout)

    def transcribe(self, pcm16: bytes, lang: str) -> str:
        response = self.client.post(
            self.URL,
            headers=self.headers,
            data={"model_id": self.model, "language_code": self.CODES.get(lang, lang), "tag_audio_events": "false"},
            files={"file": ("speech.wav", wav_bytes(pcm16, RATE), "audio/wav")},
        )
        if response.status_code != 200:
            raise STTError(f"ElevenLabs STT HTTP {response.status_code}")
        return str(response.json().get("text", "")).strip()


class AzureSTT:
    """Azure Speech short-audio REST (utterances up to 60 s)."""

    name = "azure"
    LOCALES = {"uz": "uz-UZ", "ru": "ru-RU"}

    def __init__(self, key: str, region: str, timeout: float = 8.0) -> None:
        self.url = f"https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1"
        self.headers = {"Ocp-Apim-Subscription-Key": key,
                        "Content-Type": f"audio/wav; codecs=audio/pcm; samplerate={RATE}"}
        self.client = httpx.Client(timeout=timeout)

    def transcribe(self, pcm16: bytes, lang: str) -> str:
        response = self.client.post(self.url, headers=self.headers, content=wav_bytes(pcm16, RATE),
                                    params={"language": self.LOCALES.get(lang, lang), "format": "simple"})
        if response.status_code != 200:
            raise STTError(f"Azure STT HTTP {response.status_code}")
        data = response.json()
        if data.get("RecognitionStatus") not in ("Success", "NoMatch", "InitialSilenceTimeout"):
            raise STTError(f"Azure STT {data.get('RecognitionStatus')}")
        return str(data.get("DisplayText", "")).strip()


class FallbackSTT:
    def __init__(self, providers: list[STT]) -> None:
        self.providers = providers

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.providers]

    def transcribe(self, pcm16: bytes, lang: str) -> STTResult:
        errors: list[str] = []
        started = time.perf_counter()
        for provider in self.providers:
            try:
                text = provider.transcribe(pcm16, lang)
                return STTResult(text, provider.name, int((time.perf_counter() - started) * 1000), errors)
            except Exception as error:  # try the next provider
                log.warning("STT %s failed: %s", provider.name, error)
                errors.append(f"{provider.name}: {type(error).__name__}")
        raise STTError("all STT providers failed: " + "; ".join(errors or ["none configured"]))


def make_stt(settings) -> FallbackSTT:
    providers: list[STT] = []
    for name in settings.stt_providers:
        if name == "own":
            if settings.uz_stt_url:
                providers.append(OwnWhisperHTTP(settings.uz_stt_url, settings.uz_stt_token, settings.stt_timeout_sec))
            if settings.uz_stt_model_path:
                providers.append(LocalFasterWhisper(settings.uz_stt_model_path))
        elif name == "elevenlabs" and settings.elevenlabs_api_key:
            providers.append(ElevenLabsSTT(settings.elevenlabs_api_key, settings.elevenlabs_stt_model,
                                           settings.stt_timeout_sec))
        elif name == "azure" and settings.azure_speech_key and settings.azure_speech_region:
            providers.append(AzureSTT(settings.azure_speech_key, settings.azure_speech_region, settings.stt_timeout_sec))
    return FallbackSTT(providers)
