"""Settings from environment variables and outreach_call/.env (keys are typed there by the user only)."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path

from dotenv import dotenv_values

PROJECT_DIR = Path(__file__).resolve().parents[2]

# Advertising calls are banned 18:00-09:00 Asia/Tashkent (since 2026-11-01). Config may only narrow this.
LEGAL_START = time(9, 0)
LEGAL_END = time(18, 0)


def _time(value: str, default: time) -> time:
    return time.fromisoformat(value) if value else default


def _list(value: str, default: str) -> list[str]:
    return [item.strip().lower() for item in (value or default).split(",") if item.strip()]


@dataclass
class Settings:
    # ---- contract / rules ----
    dry_run: bool = True  # master switch: only CALL_DRY_RUN=false allows real calls
    window_start: time = LEGAL_START
    window_end: time = LEGAL_END
    max_call_seconds: int = 180  # a call is cut after this; no call starts later than window_end minus this
    late_policy: str = "defer"  # a queued call that missed today's window: "defer" to next window or "drop"
    frequency_cap: int = 1
    frequency_days: int = 7
    db_path: str = str(PROJECT_DIR / "data" / "call.sqlite3")
    scheduler_seconds: float = 15.0
    store_live_transcripts: bool = False  # dry-run and demo transcripts are always kept

    # ---- money (UZS, integers) ----
    price_uzs_per_min: int = 250  # telephony, per billed minute
    ai_price_uzs_per_min: int = 350  # STT + TTS + LLM per talk minute
    billing_increment_sec: int = 60  # telephony rounds up to this
    expected_call_seconds: int = 70  # used by estimate_cost

    # ---- restaurant names (restaurant_id -> spoken name), until Refill core sends one ----
    restaurant_names: dict[str, str] = field(default_factory=lambda: {"demo-restaurant": "Demo Osh"})
    default_restaurant_name: str = "restoran"

    # ---- service ----
    api_key: str = field(default="", repr=False)
    callback_secret: str = field(default="", repr=False)
    contact_resolver_url: str = ""
    telephony: str = "none"  # none | twilio (see NOTES.md)

    # ---- LLM ----
    llm_mode: str = "hybrid"  # in-call: hybrid = keywords for clear short answers, Claude otherwise | always | off
    # In-call turn understanding sits on the latency path: the smallest model, thinking off, short timeout, no retry.
    turn_llm_model: str = "claude-haiku-5-5"
    turn_llm_effort: str = "low"
    turn_llm_timeout_sec: float = 2.0
    # After-call insight extraction (latency does not matter there): the most capable model.
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "low"
    llm_timeout_sec: float = 6.0
    anthropic_api_key: str = field(default="", repr=False)  # empty: the SDK's own lookup (env, `ant auth login`)
    # Interview insight: hybrid = Claude for voice-demo and live calls (if credentials), keywords for simulated
    # dry runs | always = Claude whenever possible | off = keywords only.
    insight_llm: str = "hybrid"
    insight_timeout_sec: float = 20.0

    # ---- push finished interview results to Refill core ----
    result_webhook_url: str = ""  # e.g. http://127.0.0.1:8700/internal/outreach_result
    refill_token: str = field(default="", repr=False)  # sent as X-Refill-Token

    # ---- STT ----
    stt_providers: list[str] = field(default_factory=lambda: ["own", "elevenlabs", "azure"])
    uz_stt_url: str = ""
    uz_stt_token: str = field(default="", repr=False)
    uz_stt_model_path: str = ""
    stt_timeout_sec: float = 8.0
    demo_phone_audio: bool = True  # voice demo: pass the mic through 8 kHz u-law before STT, as a phone line would

    # ---- TTS ----
    tts_providers: list[str] = field(default_factory=lambda: ["azure", "elevenlabs", "edge"])
    tts_timeout_sec: float = 8.0

    # ---- provider keys (never logged) ----
    elevenlabs_api_key: str = field(default="", repr=False)
    elevenlabs_stt_model: str = "scribe_v2"
    elevenlabs_tts_model: str = "eleven_v4_turbo"
    elevenlabs_voice_uz: str = ""
    elevenlabs_voice_ru: str = ""
    azure_speech_key: str = field(default="", repr=False)
    azure_speech_region: str = ""
    azure_voice_uz: str = "uz-UZ-MadinaNeural"
    azure_voice_ru: str = "ru-RU-SvetlanaNeural"

    def __post_init__(self) -> None:
        self.window_start = max(self.window_start, LEGAL_START)
        self.window_end = min(self.window_end, LEGAL_END)
        if self.window_start >= self.window_end:
            raise ValueError("call window is empty")
        if self.late_policy not in ("defer", "drop"):
            raise ValueError("CALL_LATE_POLICY must be 'defer' or 'drop'")
        if self.llm_mode not in ("hybrid", "always", "off"):
            raise ValueError("CALL_LLM_MODE must be hybrid, always or off")
        if self.insight_llm not in ("hybrid", "always", "off"):
            raise ValueError("CALL_INSIGHT_LLM must be hybrid, always or off")

    def restaurant_name(self, restaurant_id: str) -> str:
        return self.restaurant_names.get(restaurant_id, self.default_restaurant_name)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        if env is None:
            env = {**dotenv_values(PROJECT_DIR / ".env"), **os.environ}

        def get(name: str, default: str = "") -> str:
            return (env.get(name) or default).strip()

        names = get("CALL_RESTAURANT_NAMES")
        return cls(
            dry_run=get("CALL_DRY_RUN", "true").lower() != "false",
            window_start=_time(get("CALL_WINDOW_START"), LEGAL_START),
            window_end=_time(get("CALL_WINDOW_END"), LEGAL_END),
            max_call_seconds=int(get("CALL_MAX_SECONDS", "180")),
            late_policy=get("CALL_LATE_POLICY", "defer").lower(),
            frequency_cap=int(get("CALL_FREQUENCY_CAP", "1")),
            frequency_days=int(get("CALL_FREQUENCY_DAYS", "7")),
            db_path=get("CALL_DB_PATH", cls.db_path),
            scheduler_seconds=float(get("CALL_SCHEDULER_SECONDS", "15")),
            store_live_transcripts=get("CALL_STORE_LIVE_TRANSCRIPTS", "false").lower() == "true",
            price_uzs_per_min=int(get("CALL_PRICE_UZS_PER_MIN", "250")),
            ai_price_uzs_per_min=int(get("CALL_AI_PRICE_UZS_PER_MIN", "350")),
            billing_increment_sec=int(get("CALL_BILLING_INCREMENT_SEC", "60")),
            expected_call_seconds=int(get("CALL_EXPECTED_SECONDS", "70")),
            restaurant_names=json.loads(names) if names else {"demo-restaurant": "Demo Osh"},
            default_restaurant_name=get("CALL_DEFAULT_RESTAURANT_NAME", "restoran"),
            api_key=get("CALL_API_KEY"),
            callback_secret=get("CALL_CALLBACK_SECRET"),
            contact_resolver_url=get("CALL_CONTACT_RESOLVER_URL"),
            telephony=get("CALL_TELEPHONY", "none").lower(),
            llm_mode=get("CALL_LLM_MODE", "hybrid").lower(),
            turn_llm_model=get("CALL_TURN_LLM_MODEL", "claude-haiku-5-5"),
            turn_llm_effort=get("CALL_TURN_LLM_EFFORT", "low"),
            turn_llm_timeout_sec=float(get("CALL_TURN_LLM_TIMEOUT_SEC", "2")),
            llm_model=get("CALL_LLM_MODEL", "claude-opus-5-5"),
            llm_effort=get("CALL_LLM_EFFORT", "low"),
            llm_timeout_sec=float(get("CALL_LLM_TIMEOUT_SEC", "6")),
            anthropic_api_key=get("ANTHROPIC_API_KEY"),
            insight_llm=get("CALL_INSIGHT_LLM", "hybrid").lower(),
            result_webhook_url=get("CALL_RESULT_WEBHOOK_URL"),
            refill_token=get("CALL_REFILL_TOKEN"),
            stt_providers=_list(get("CALL_STT_PROVIDERS"), "own,elevenlabs,azure"),
            uz_stt_url=get("UZ_STT_URL"),
            uz_stt_token=get("UZ_STT_TOKEN"),
            uz_stt_model_path=get("UZ_STT_MODEL_PATH"),
            stt_timeout_sec=float(get("CALL_STT_TIMEOUT_SEC", "8")),
            demo_phone_audio=get("CALL_DEMO_PHONE_AUDIO", "true").lower() != "false",
            tts_providers=_list(get("CALL_TTS_PROVIDERS"), "azure,elevenlabs,edge"),
            tts_timeout_sec=float(get("CALL_TTS_TIMEOUT_SEC", "8")),
            elevenlabs_api_key=get("ELEVENLABS_API_KEY"),
            elevenlabs_stt_model=get("ELEVENLABS_STT_MODEL", "scribe_v2"),
            elevenlabs_tts_model=get("ELEVENLABS_TTS_MODEL", "eleven_v4_turbo"),
            elevenlabs_voice_uz=get("ELEVENLABS_VOICE_UZ"),
            elevenlabs_voice_ru=get("ELEVENLABS_VOICE_RU"),
            azure_speech_key=get("AZURE_SPEECH_KEY"),
            azure_speech_region=get("AZURE_SPEECH_REGION"),
            azure_voice_uz=get("AZURE_VOICE_UZ", "uz-UZ-MadinaNeural"),
            azure_voice_ru=get("AZURE_VOICE_RU", "ru-RU-SvetlanaNeural"),
        )
