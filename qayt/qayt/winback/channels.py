"""Channels for the win-back funnel: the real SMS (8701) and call (8702) services over HTTP (contract v1.2),
or in-process fallbacks when a service is not running (dry-run only, clearly marked in every result).
"""
from __future__ import annotations

import hashlib

from ..config import ChannelPrices
from ..outreach.base import result
from ..outreach.channels import HttpChannel
from .reasons import LABEL_UZ, REASONS

CONFUSABLE = {
    "food_quality": "wrong_or_missing_items", "wrong_or_missing_items": "food_quality",
    "late_delivery": "courier_behaviour", "courier_behaviour": "late_delivery", "price": "switched_competitor",
    "switched_competitor": "price", "moved_or_away": "other", "ordering_problem": "other",
    "health_diet": "other", "other": "price",
}


def _u(key: str) -> float:
    return int(hashlib.sha256(key.encode()).hexdigest()[:13], 16) / 16 ** 13


class FallbackSms:
    """In-process dry-run SMS: consent/control/opt-out checks only. Used when the SMS service is down."""

    name = "sms"
    kind = "fallback"

    def __init__(self) -> None:
        self.prices = ChannelPrices()

    def estimate_cost(self, req: dict) -> int:
        return 0 if req.get("variant") == "control" else self.prices.cost("sms")

    def send(self, req: dict) -> dict:
        if req.get("variant") == "control":
            return result(req, "blocked", "control_group")
        if not (req.get("consent") or {}).get("sms"):
            return result(req, "blocked", "no_consent")
        res = result(req, "sent", cost=self.prices.cost("sms"), provider_ref="qayt-fallback",
                     detail="dry-run in-process fallback (SMS service not running)")
        res["dry_run"] = True
        return res


class FallbackCall:
    """In-process dry-run interview: answers come from the hidden reason with some extraction noise.

    Only used when the call service is down; the real path is the call service's interview script + extractor.
    """

    name = "call"
    kind = "fallback"

    def __init__(self) -> None:
        self.prices = ChannelPrices()

    def estimate_cost(self, req: dict) -> int:
        return 0 if req.get("variant") == "control" else self.prices.cost("call")

    def send(self, req: dict) -> dict:
        if req.get("variant") == "control":
            return result(req, "blocked", "control_group")
        if not (req.get("consent") or {}).get("call"):
            return result(req, "blocked", "no_consent")
        sim = req.get("simulate") or {}
        rid = req["request_id"]
        u = _u("ans:" + rid)
        answer = sim.get("answer") or ("no_answer" if u < 0.15 else "declined" if u < 0.18 else
                                       "opt_out" if u < 0.20 else "answers")
        if answer == "no_answer":
            res = result(req, "no_answer")
        else:
            res = result(req, "completed", cost=self.prices.cost("call"), outcome=None)
            res["outcome"] = {"declined": "declined", "opt_out": "opt_out"}.get(answer, "interviewed")
        res["purpose"] = "interview"
        res["insight"] = None
        if res.get("outcome") == "interviewed":
            true = sim.get("reason") or "other"
            reason = true if _u("x:" + rid) < 0.88 else CONFUSABLE.get(true, "other")
            det = sim.get("detail") or {}
            res["insight"] = {
                "reason": reason,
                "details": {"dish": det.get("dish"), "branch": det.get("branch"),
                            "approx_date": det.get("approx_date"), "note": None},
                "sentiment": "neutral" if reason in ("moved_or_away", "health_diet") else "negative",
                "summary": f"{LABEL_UZ.get(reason, reason)} (fallback simulyatsiya)",
                "quote": "",
                "wants_callback": bool(sim.get("wants_callback")),
                "language": req.get("language"),
                "source": "qayt_fallback_sim", "model": None, "confidence": 0.5,
            }
        res["dry_run"] = True
        return res


def get_channels(use_services: bool = True) -> dict[str, object]:
    """HTTP clients when the services answer, else in-process fallbacks."""
    out: dict[str, object] = {}
    for name, fb in (("sms", FallbackSms), ("call", FallbackCall)):
        h = HttpChannel(name, timeout=30.0)
        if use_services and h.healthy():
            h.kind = "service"  # type: ignore[attr-defined]
            out[name] = h
        else:
            out[name] = fb()
    return out


assert set(CONFUSABLE) == set(REASONS)
