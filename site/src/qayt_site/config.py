"""Settings from the environment and site/.env. Secrets are read here and never logged or returned."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

PROJECT_DIR = Path(__file__).resolve().parents[2]  # site/
ROOT = PROJECT_DIR.parent                           # repo root
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _flag(v: str, default: bool) -> bool:
    if v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 8703
    # upstreams (inside Docker they share one network namespace, so 127.0.0.1 works there too)
    qayt_url: str = "http://127.0.0.1:8700"
    call_url: str = "http://127.0.0.1:8702"
    sms_url: str = "http://127.0.0.1:8701"
    # storage: our own DB (read-write) + the services' DBs (read-only, for the SMS step)
    db_path: str = str(PROJECT_DIR / "var" / "site.sqlite3")
    sms_db: str = str(ROOT / "outreach_sms" / "data" / "sms.sqlite3")
    winback_db: str = str(ROOT / "qayt" / "var" / "winback.sqlite3")
    # public mode: read-only gateway, dry-run checked, limits on
    public_mode: bool = True
    trust_proxy: bool = False  # True behind Caddy: client IP = last X-Forwarded-For entry
    admin_token: str = field(default="", repr=False)
    demo_code: str = field(default="", repr=False)
    secret: str = field(default="", repr=False)
    demo_samples: list[str] = field(default_factory=lambda: ["interview"])
    # limits (per client IP unless said otherwise)
    calls_per_hour: int = 6
    calls_concurrent_per_ip: int = 1
    calls_concurrent_total: int = 4
    call_max_seconds: int = 240
    call_max_mb: int = 25
    api_per_min: int = 120
    pilot_per_hour: int = 5
    events_per_min: int = 60
    public_stats: bool = False
    default_lang: str = "uz"

    def __post_init__(self) -> None:
        if not self.secret:
            # cookies (demo code, admin) are signed with this; random = they reset when the process restarts
            self.secret = secrets.token_hex(32)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        if env is None:
            env = {**{k: v for k, v in dotenv_values(PROJECT_DIR / ".env").items() if v is not None}, **os.environ}

        def get(name: str, default: str = "") -> str:
            return (env.get(name) or default).strip()

        d = cls.__dataclass_fields__
        return cls(
            host=get("SITE_HOST", d["host"].default),
            port=int(get("SITE_PORT", str(d["port"].default))),
            qayt_url=get("SITE_QAYT_URL", d["qayt_url"].default).rstrip("/"),
            call_url=get("SITE_CALL_URL", d["call_url"].default).rstrip("/"),
            sms_url=get("SITE_SMS_URL", d["sms_url"].default).rstrip("/"),
            db_path=get("SITE_DB", d["db_path"].default),
            sms_db=get("SITE_SMS_DB", d["sms_db"].default),
            winback_db=get("SITE_WINBACK_DB", d["winback_db"].default),
            public_mode=_flag(get("SITE_PUBLIC_MODE"), True),
            trust_proxy=_flag(get("SITE_TRUST_PROXY"), False),
            admin_token=get("SITE_ADMIN_TOKEN"),
            demo_code=get("SITE_DEMO_CODE"),
            secret=get("SITE_SECRET"),
            demo_samples=[s.strip() for s in get("SITE_DEMO_SAMPLES", "interview").split(",") if s.strip()],
            calls_per_hour=int(get("SITE_CALLS_PER_HOUR", "6")),
            calls_concurrent_per_ip=int(get("SITE_CALLS_CONCURRENT_PER_IP", "1")),
            calls_concurrent_total=int(get("SITE_CALLS_CONCURRENT_TOTAL", "4")),
            call_max_seconds=int(get("SITE_CALL_MAX_SECONDS", "240")),
            call_max_mb=int(get("SITE_CALL_MAX_MB", "25")),
            api_per_min=int(get("SITE_API_PER_MIN", "120")),
            pilot_per_hour=int(get("SITE_PILOT_PER_HOUR", "5")),
            events_per_min=int(get("SITE_EVENTS_PER_MIN", "60")),
            public_stats=_flag(get("SITE_PUBLIC_STATS"), False),
            default_lang=get("SITE_DEFAULT_LANG", "uz"),
        )
