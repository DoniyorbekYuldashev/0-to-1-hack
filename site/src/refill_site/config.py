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
    refill_url: str = "http://127.0.0.1:8700"
    sms_url: str = "http://127.0.0.1:8701"
    # storage: our own DB (read-write) + Refill's campaigns store (read-only: offers, results vs control groups)
    db_path: str = str(PROJECT_DIR / "var" / "site.sqlite3")
    campaigns_db: str = str(ROOT / "refill" / "var" / "campaigns.sqlite3")
    # public mode: read-only gateway, dry-run checked, limits on
    public_mode: bool = True
    trust_proxy: bool = False  # True behind Caddy: client IP = last X-Forwarded-For entry
    admin_token: str = field(default="", repr=False)
    secret: str = field(default="", repr=False)
    # limits (per client IP unless said otherwise)
    api_per_min: int = 120
    pilot_per_hour: int = 5
    events_per_min: int = 60
    public_stats: bool = False
    default_lang: str = "uz"

    def __post_init__(self) -> None:
        if not self.secret:
            # cookies (admin) are signed with this; random = they reset when the process restarts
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
            refill_url=get("SITE_REFILL_URL", d["refill_url"].default).rstrip("/"),
            sms_url=get("SITE_SMS_URL", d["sms_url"].default).rstrip("/"),
            db_path=get("SITE_DB", d["db_path"].default),
            campaigns_db=get("SITE_CAMPAIGNS_DB", d["campaigns_db"].default),
            public_mode=_flag(get("SITE_PUBLIC_MODE"), True),
            trust_proxy=_flag(get("SITE_TRUST_PROXY"), False),
            admin_token=get("SITE_ADMIN_TOKEN"),
            secret=get("SITE_SECRET"),
            api_per_min=int(get("SITE_API_PER_MIN", "120")),
            pilot_per_hour=int(get("SITE_PILOT_PER_HOUR", "5")),
            events_per_min=int(get("SITE_EVENTS_PER_MIN", "60")),
            public_stats=_flag(get("SITE_PUBLIC_STATS"), False),
            default_lang=get("SITE_DEFAULT_LANG", "uz"),
        )
