"""Text-to-speech for Uzbek and Russian. Order from CALL_TTS_PROVIDERS (default azure, elevenlabs, edge).

- azure: uz-UZ-MadinaNeural / ru-RU-SvetlanaNeural, 16 kHz PCM (8 kHz u-law is a header change for phones).
- elevenlabs: Uzbek only on the v3 / v4 model family; needs a voice id per language.
- edge: no key, unofficial Microsoft Edge read-aloud voices. Demo/rehearsal only, never production.

Synthesized lines are cached on disk: script lines repeat across calls (greeting, closings), so most turns
cost nothing and start instantly.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from xml.sax.saxutils import escape

import httpx

from .audio import wav_bytes

log = logging.getLogger("outreach_call.tts")


class TTSError(RuntimeError):
    pass


@dataclass
class Audio:
    data: bytes
    mime: str  # audio/wav | audio/mpeg


@dataclass
class TTSResult:
    audio: Audio
    provider: str
    ms: int
    cached: bool = False


class TTS(Protocol):
    name: str

    def voice(self, lang: str) -> str: ...

    def synthesize(self, text: str, lang: str) -> Audio: ...


class AzureTTS:
    name = "azure"

    def __init__(self, key: str, region: str, voice_uz: str, voice_ru: str, timeout: float = 8.0) -> None:
        self.url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
        self.headers = {
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm",
            "User-Agent": "refill-call",
        }
        self.voices = {"uz": voice_uz, "ru": voice_ru}
        self.client = httpx.Client(timeout=timeout)

    def voice(self, lang: str) -> str:
        return self.voices["ru" if lang == "ru" else "uz"]

    def synthesize(self, text: str, lang: str) -> Audio:
        voice = self.voice(lang)
        locale = "-".join(voice.split("-")[:2])
        ssml = (f"<speak version='1.0' xml:lang='{locale}'><voice name='{voice}'>"
                f"{escape(text)}</voice></speak>")
        response = self.client.post(self.url, headers=self.headers, content=ssml.encode("utf-8"))
        if response.status_code != 200:
            raise TTSError(f"Azure TTS HTTP {response.status_code}")
        return Audio(response.content, "audio/wav")


class ElevenLabsTTS:
    name = "elevenlabs"

    def __init__(self, api_key: str, model: str, voice_uz: str, voice_ru: str, timeout: float = 8.0) -> None:
        self.headers = {"xi-api-key": api_key}
        self.model = model
        self.voices = {"uz": voice_uz, "ru": voice_ru or voice_uz}
        self.client = httpx.Client(timeout=timeout)

    def voice(self, lang: str) -> str:
        return self.voices["ru" if lang == "ru" else "uz"]

    def synthesize(self, text: str, lang: str) -> Audio:
        voice = self.voice(lang)
        if not voice:
            raise TTSError("no ElevenLabs voice id for this language")
        response = self.client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
            params={"output_format": "pcm_16000"},
            headers=self.headers,
            json={"text": text, "model_id": self.model},
        )
        if response.status_code != 200:
            raise TTSError(f"ElevenLabs TTS HTTP {response.status_code}")
        return Audio(wav_bytes(response.content, 16000), "audio/wav")


class EdgeTTS:
    """Demo-only fallback that needs no key (pip extra `free-tts`)."""

    name = "edge"
    VOICES = {"uz": "uz-UZ-MadinaNeural", "ru": "ru-RU-SvetlanaNeural"}

    def __init__(self) -> None:
        import edge_tts  # noqa: F401  (fail early if the extra is not installed)

    def voice(self, lang: str) -> str:
        return self.VOICES["ru" if lang == "ru" else "uz"]

    def synthesize(self, text: str, lang: str) -> Audio:
        import edge_tts

        async def run() -> bytes:
            chunks: list[bytes] = []
            async for chunk in edge_tts.Communicate(text, self.voice(lang)).stream():
                if chunk.get("type") == "audio":
                    chunks.append(chunk["data"])
            return b"".join(chunks)

        data = asyncio.run(run())  # called from a worker thread, so a fresh event loop is fine
        if not data:
            raise TTSError("edge TTS returned no audio")
        return Audio(data, "audio/mpeg")


class FallbackTTS:
    def __init__(self, providers: list[TTS], cache_dir: str | None = None) -> None:
        self.providers = providers
        self.cache = Path(cache_dir) if cache_dir else None
        if self.cache:
            self.cache.mkdir(parents=True, exist_ok=True)

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.providers]

    def _key(self, provider: TTS, text: str, lang: str) -> str:
        return hashlib.sha1(f"{provider.name}|{provider.voice(lang)}|{text}".encode()).hexdigest()

    def synthesize(self, text: str, lang: str) -> TTSResult:
        started = time.perf_counter()
        errors: list[str] = []
        for provider in self.providers:
            key = self._key(provider, text, lang)
            if self.cache:
                for ext, mime in ((".wav", "audio/wav"), (".mp3", "audio/mpeg")):
                    path = self.cache / f"{key}{ext}"
                    if path.exists():
                        return TTSResult(Audio(path.read_bytes(), mime), provider.name,
                                         int((time.perf_counter() - started) * 1000), cached=True)
            try:
                audio = provider.synthesize(text, lang)
            except Exception as error:  # try the next provider
                log.warning("TTS %s failed: %s", provider.name, error)
                errors.append(f"{provider.name}: {type(error).__name__}")
                continue
            if self.cache:
                ext = ".mp3" if audio.mime == "audio/mpeg" else ".wav"
                (self.cache / f"{key}{ext}").write_bytes(audio.data)
            return TTSResult(audio, provider.name, int((time.perf_counter() - started) * 1000))
        raise TTSError("all TTS providers failed: " + "; ".join(errors or ["none configured"]))


def make_tts(settings, cache_dir: str | None = None) -> FallbackTTS:
    providers: list[TTS] = []
    for name in settings.tts_providers:
        if name == "azure" and settings.azure_speech_key and settings.azure_speech_region:
            providers.append(AzureTTS(settings.azure_speech_key, settings.azure_speech_region,
                                      settings.azure_voice_uz, settings.azure_voice_ru, settings.tts_timeout_sec))
        elif name == "elevenlabs" and settings.elevenlabs_api_key and settings.elevenlabs_voice_uz:
            providers.append(ElevenLabsTTS(settings.elevenlabs_api_key, settings.elevenlabs_tts_model,
                                           settings.elevenlabs_voice_uz, settings.elevenlabs_voice_ru,
                                           settings.tts_timeout_sec))
        elif name == "edge":
            try:
                providers.append(EdgeTTS())
            except ImportError:
                log.info("edge TTS not installed (uv run --extra free-tts ...)")
    return FallbackTTS(providers, cache_dir)
