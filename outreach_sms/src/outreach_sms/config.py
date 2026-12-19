"""Settings from environment variables and outreach_sms/.env."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path

from dotenv import dotenv_values

PROJECT_DIR = Path(__file__).resolve().parents[2]

# PP-265 cl. 11(v): no advertising notifications 18:00-09:00. Config may only narrow this window.
LEGAL_START = time(9, 0)
LEGAL_END = time(18, 0)


def _time(value: str, default: time) -> time:
    return time.fromisoformat(value) if value else default


@dataclass
class Settings:
    dry_run: bool = True
    provider: str = "eskiz"
    sender: str = "4546"
    price_uzs_per_segment: int = 175
    window_start: time = LEGAL_START
    window_end: time = LEGAL_END
    late_policy: str = "defer"
    frequency_cap: int = 1
    frequency_days: int = 7
    opt_out_contact: str = "STOP"
    db_path: str = str(PROJECT_DIR / "data" / "sms.sqlite3")
    scheduler_seconds: float = 15.0
    api_key: str = field(default="", repr=False)
    callback_secret: str = field(default="", repr=False)
    public_base_url: str = ""
    contact_resolver_url: str = ""
    eskiz_email: str = ""
    eskiz_password: str = field(default="", repr=False)
    playmobile_base_url: str = ""
    playmobile_login: str = ""
    playmobile_password: str = field(default="", repr=False)
    android_url: str = ""
    android_user: str = ""
    android_password: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        self.window_start = max(self.window_start, LEGAL_START)
        self.window_end = min(self.window_end, LEGAL_END)
        if self.window_start >= self.window_end:
            raise ValueError("SMS window is empty")
        if self.late_policy not in ("defer", "drop"):
            raise ValueError("SMS_LATE_POLICY must be 'defer' or 'drop'")
        if self.provider not in ("eskiz", "playmobile", "android"):
            raise ValueError("SMS_PROVIDER must be 'eskiz', 'playmobile' or 'android'")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        if env is None:
            env = {**dotenv_values(PROJECT_DIR / ".env"), **os.environ}

        def get(name: str, default: str = "") -> str:
            return (env.get(name) or default).strip()

        return cls(
            # Only an explicit "false" turns live sending on.
            dry_run=get("SMS_DRY_RUN", "true").lower() != "false",
            provider=get("SMS_PROVIDER", "eskiz").lower(),
            sender=get("SMS_SENDER", "4546"),
            price_uzs_per_segment=int(get("SMS_PRICE_UZS_PER_SEGMENT", "175")),
            window_start=_time(get("SMS_WINDOW_START"), LEGAL_START),
            window_end=_time(get("SMS_WINDOW_END"), LEGAL_END),
            late_policy=get("SMS_LATE_POLICY", "defer").lower(),
            frequency_cap=int(get("SMS_FREQUENCY_CAP", "1")),
            frequency_days=int(get("SMS_FREQUENCY_DAYS", "7")),
            opt_out_contact=get("SMS_OPT_OUT_CONTACT", "STOP"),
            db_path=get("SMS_DB_PATH", cls.db_path),
            scheduler_seconds=float(get("SMS_SCHEDULER_SECONDS", "15")),
            api_key=get("SMS_API_KEY"),
            callback_secret=get("SMS_CALLBACK_SECRET"),
            public_base_url=get("SMS_PUBLIC_BASE_URL").rstrip("/"),
            contact_resolver_url=get("SMS_CONTACT_RESOLVER_URL"),
            eskiz_email=get("ESKIZ_EMAIL"),
            eskiz_password=get("ESKIZ_PASSWORD"),
            playmobile_base_url=get("PLAYMOBILE_BASE_URL").rstrip("/"),
            playmobile_login=get("PLAYMOBILE_LOGIN"),
            playmobile_password=get("PLAYMOBILE_PASSWORD"),
            android_url=get("ANDROID_SMS_URL"),
            android_user=get("ANDROID_SMS_USER"),
            android_password=get("ANDROID_SMS_PASSWORD"),
        )
