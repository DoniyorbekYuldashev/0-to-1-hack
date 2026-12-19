"""Paths, settings and constants. Values come from .env (never printed)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
PKG_DIR = Path(__file__).resolve().parent

load_dotenv(PROJECT_DIR / ".env")

# Runtime files (DuckDB, models, plans, logs). REFILL_VAR_DIR moves them (tests use a temp dir).
VAR_DIR = Path(os.environ.get("REFILL_VAR_DIR") or PROJECT_DIR / "var")
DATA_DIR = PKG_DIR / "data"
SKILLS_DIR = PKG_DIR / "skills"

TZ = ZoneInfo("Asia/Tashkent")


def env(name: str, default: str | None = None) -> str | None:
    val = os.environ.get(name)
    return val if val not in (None, "") else default


def source() -> str:
    """simulator | delever | csv (env REFILL_SOURCE)."""
    return (env("REFILL_SOURCE", "simulator") or "simulator").lower()


def db_path() -> Path:
    """Each source has its own DuckDB file, so demo data never mixes with real Delever data."""
    p = env("REFILL_DB")
    if p:
        return Path(p)
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    return VAR_DIR / {"simulator": "refill.duckdb", "delever": "refill_delever.duckdb", "csv": "refill_csv.duckdb"}.get(
        source(), "refill.duckdb")


@dataclass(frozen=True)
class ChannelPrices:
    """Unit costs in UZS. Config, not truth: override with env vars.

    Defaults aligned with the channel services (contract v1.2): SMS 175 so'm per segment (Eskiz advertising price,
    outreach_sms/NOTES.md); a call is telephony ~250 so'm/min + speech/LLM ~350 so'm/min (outreach_call/config.py),
    so REFILL_CALL_PRICE_UZS_PER_MIN = 600 all-in. The services' /estimate stays the source of truth per request.
    """

    push: int = int(env("PUSH_PRICE_UZS", "0") or 0)
    telegram: int = int(env("TELEGRAM_PRICE_UZS", "0") or 0)
    sms: int = int(env("REFILL_SMS_PRICE_UZS_PER_SEGMENT", env("SMS_PRICE_UZS_PER_SEGMENT", "175")) or 175)
    call_per_min: int = int(env("REFILL_CALL_PRICE_UZS_PER_MIN", "600") or 600)
    call_avg_min: float = float(env("CALL_AVG_MIN", "1.5") or 1.5)

    def cost(self, channel: str, segments: int = 1) -> int:
        if channel == "push":
            return self.push
        if channel == "telegram":
            return self.telegram
        if channel == "sms":
            return self.sms * max(1, segments)
        if channel == "call":
            return int(round(self.call_per_min * self.call_avg_min))
        raise ValueError(f"unknown channel {channel}")


@dataclass
class Guardrails:
    """Owner-level limits the agent can never cross."""

    margin_floor_pct: float = 0.30      # contribution margin after discount must stay >= this
    max_discount_pct: int = 25
    daily_budget_cap_uzs: int = 5_000_000
    weekly_contacts_per_guest: int = 1  # promo messages per guest per 7 days (all channels)
    sms_call_window: tuple[int, int] = (9, 18)  # Asia/Tashkent, law since 2026-11-01
    control_share: float = 0.10
    dry_run: bool = field(default_factory=lambda: env("REFILL_DRY_RUN", "1") != "0")


CHANNELS = ("push", "telegram", "sms", "call")  # every channel in the history (uplift model encoding, simulator)
# channels Refill uses for new campaigns: no AI calls since the Mindbox pivot (push/Telegram first, SMS last)
OUTREACH_CHANNELS = ("push", "telegram", "sms")
DISCOUNT_LEVELS = (0, 10, 15, 20)
CAMPAIGN_WINDOW_DAYS = 7
MODEL = env("REFILL_MODEL", "claude-opus-5-5")
