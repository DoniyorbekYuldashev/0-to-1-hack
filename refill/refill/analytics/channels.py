"""Channel availability per guest: consent, opt-out, legal send window, frequency cap."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from ..config import CHANNELS, Guardrails


def in_sms_call_window(ts: datetime, g: Guardrails | None = None) -> bool:
    g = g or Guardrails()
    return g.sms_call_window[0] <= ts.hour < g.sms_call_window[1]


def availability(profile: pd.DataFrame, send_at: datetime, g: Guardrails | None = None) -> pd.DataFrame:
    """Boolean frame guest x channel: may we send this guest a promo on this channel at send_at?"""
    g = g or Guardrails()
    window = in_sms_call_window(send_at, g)
    out = pd.DataFrame(index=profile.index)
    out["push"] = profile["consent_push"].fillna(False).astype(bool)
    out["telegram"] = profile["consent_telegram"].fillna(False).astype(bool)
    out["sms"] = (profile["consent_sms"].fillna(False) & ~profile["opted_out_sms"].fillna(False)).astype(bool) & window
    out["call"] = (profile["consent_call"].fillna(False) & ~profile["opted_out_call"].fillna(False)).astype(bool) & window
    return out[list(CHANNELS)]


def block_reason(row: pd.Series, channel: str, send_at: datetime, g: Guardrails | None = None) -> str | None:
    """Why a single guest cannot get this channel now (mirrors the outreach contract's check())."""
    g = g or Guardrails()
    if channel in ("sms", "call"):
        if not bool(row.get(f"consent_{channel}", False)):
            return "no_consent"
        if bool(row.get(f"opted_out_{channel}", False)):
            return "opted_out"
        if not in_sms_call_window(send_at, g):
            return "quiet_hours"
    elif channel == "push" and not bool(row.get("consent_push", False)):
        return "no_consent"
    elif channel == "telegram" and not bool(row.get("consent_telegram", False)):
        return "no_consent"
    return None
