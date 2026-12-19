"""The SMS channel for the win-back funnel: the real SMS service (8701) over HTTP (contract v1.2), or an in-process
fallback when the service is not running (dry-run only, clearly marked in every result).

The interview-call channel (8702) was removed from the funnel in the Mindbox pivot; ../outreach_call stays in the
repo, unused.
"""
from __future__ import annotations

from ..config import ChannelPrices
from ..outreach.base import result
from ..outreach.channels import HttpChannel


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
        res = result(req, "sent", cost=self.prices.cost("sms"), provider_ref="refill-fallback",
                     detail="dry-run in-process fallback (SMS service not running)")
        res["dry_run"] = True
        return res


def get_channels(use_services: bool = True) -> dict[str, object]:
    """The HTTP client when the SMS service answers, else the in-process fallback."""
    h = HttpChannel("sms", timeout=30.0)
    if use_services and h.healthy():
        h.kind = "service"  # type: ignore[attr-defined]
        return {"sms": h}
    return {"sms": FallbackSms()}
