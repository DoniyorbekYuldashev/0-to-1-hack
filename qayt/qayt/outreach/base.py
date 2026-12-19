"""Outreach channel interface (docs/outreach-contract.md v1) + shared rule checks.

Channels exchange plain JSON dicts. Every send defaults to dry_run=True.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Protocol

from ..config import TZ, Guardrails

STATUSES = {"blocked", "queued", "sent", "delivered", "failed", "answered", "no_answer", "completed"}


class Channel(Protocol):
    name: str

    def estimate_cost(self, req: dict) -> int: ...
    def check(self, req: dict, now: datetime) -> dict: ...
    def send(self, req: dict) -> dict: ...
    def status(self, request_id: str) -> dict: ...


def parse_ts(s: str | datetime | None) -> datetime | None:
    if s is None:
        return None
    if isinstance(s, datetime):
        dt = s
    else:
        dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ)


def result(req: dict, status: str, reason: str | None = None, cost: int = 0, provider_ref: str | None = None,
           outcome: str | None = None, detail: str | None = None) -> dict:
    assert status in STATUSES, status
    now = datetime.now(TZ).isoformat(timespec="seconds")
    return {
        "request_id": req.get("request_id"), "channel": req.get("channel"), "status": status, "reason": reason,
        "cost_uzs": int(cost), "provider_ref": provider_ref, "outcome": outcome,
        "events": [{"at": now, "status": status, "detail": detail or reason or ""}],
        "dry_run": bool(req.get("dry_run", True)),
    }


class RuleBook:
    """Contract rules 1-5, with in-memory frequency/opt-out state (Refill also checks its DB)."""

    def __init__(self, cap_days: int = 7, cap_count: int = 1, guard: Guardrails | None = None):
        self.cap_days = cap_days
        self.cap_count = cap_count
        self.guard = guard or Guardrails()
        self._sent: dict[tuple[str, str, str], list[datetime]] = {}
        self._opted_out: set[tuple[str, str, str]] = set()
        self._lock = threading.Lock()

    def check(self, req: dict, now: datetime, channel: str) -> dict:
        if req.get("variant") == "control":
            return {"allowed": False, "reason": "control_group"}
        key = (req.get("restaurant_id", ""), req.get("guest_ref", ""), channel)
        if key in self._opted_out:
            return {"allowed": False, "reason": "opted_out"}
        if channel in ("sms", "call"):
            if not (req.get("consent") or {}).get(channel, False):
                return {"allowed": False, "reason": "no_consent"}
            a, b = self.guard.sms_call_window
            for t in (parse_ts(req.get("send_at")) or now, now.astimezone(TZ)):
                if not (a <= t.hour < b):
                    return {"allowed": False, "reason": "quiet_hours"}
        with self._lock:
            recent = [t for t in self._sent.get(key, []) if t > now - timedelta(days=self.cap_days)]
        if len(recent) >= self.cap_count:
            return {"allowed": False, "reason": "frequency_cap"}
        return {"allowed": True, "reason": None}

    def record(self, req: dict, channel: str, at: datetime) -> None:
        key = (req.get("restaurant_id", ""), req.get("guest_ref", ""), channel)
        with self._lock:
            self._sent.setdefault(key, []).append(at)

    def opt_out(self, restaurant_id: str, guest_ref: str, channel: str) -> None:
        self._opted_out.add((restaurant_id, guest_ref, channel))
