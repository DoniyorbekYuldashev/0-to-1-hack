"""Channels: push and telegram (in-process, simulated in dry-run) + HTTP clients for sms (8701) and call (8702)."""
from __future__ import annotations

import threading
import uuid
from datetime import datetime

import httpx

from ..config import TZ, ChannelPrices, env
from .base import RuleBook, result
from .resolver import ContactResolver, FakeResolver, mask_phone


class _LocalChannel:
    """Shared logic for channels Refill sends itself (push, telegram)."""

    name = "local"

    def __init__(self, rules: RuleBook | None = None, prices: ChannelPrices | None = None,
                 resolver: ContactResolver | None = None):
        self.rules = rules or RuleBook()
        self.prices = prices or ChannelPrices()
        self.resolver = resolver or FakeResolver()
        self._results: dict[str, dict] = {}
        self._lock = threading.Lock()

    def estimate_cost(self, req: dict) -> int:
        return self.prices.cost(self.name)

    def check(self, req: dict, now: datetime) -> dict:
        consent = req.get("consent") or {}
        if self.name in consent and consent.get(self.name) is False:
            return {"allowed": False, "reason": "no_consent"}
        return self.rules.check(req, now, self.name)

    def _deliver(self, req: dict) -> tuple[str, str | None, str | None]:
        """Real delivery. Returns (status, reason, provider_ref). Override when wired to Delever."""
        return "failed", "provider_not_configured", None

    def send(self, req: dict) -> dict:
        rid = req.get("request_id") or str(uuid.uuid4())
        req = {**req, "request_id": rid, "channel": self.name}
        with self._lock:
            if rid in self._results:  # idempotent
                return self._results[rid]
        now = datetime.now(TZ)
        chk = self.check(req, now)
        if not chk["allowed"]:
            res = result(req, "blocked", chk["reason"])
        elif req.get("dry_run", True):
            res = result(req, "sent", cost=self.estimate_cost(req), provider_ref=f"dry-{rid[:8]}",
                         detail=f"dry-run {self.name}: not sent")
            self.rules.record(req, self.name, now)
        else:
            try:
                status, reason, ref = self._deliver(req)
            except Exception as e:  # never raise on provider errors
                status, reason, ref = "failed", f"provider_error: {type(e).__name__}", None
            res = result(req, status, reason, cost=self.estimate_cost(req) if status != "failed" else 0, provider_ref=ref)
            if status in ("sent", "delivered", "queued"):
                self.rules.record(req, self.name, now)
        with self._lock:
            self._results[rid] = res
        return res

    def status(self, request_id: str) -> dict:
        with self._lock:
            return self._results.get(request_id) or {"request_id": request_id, "status": "failed", "reason": "unknown_request"}


class PushChannel(_LocalChannel):
    """App push via Delever (tool mapped after the MCP key arrives). Simulated in dry-run."""

    name = "push"


class TelegramChannel(_LocalChannel):
    """Message from the restaurant's guest-facing Telegram bot (only guests who started it)."""

    name = "telegram"

    def _deliver(self, req: dict):
        contact = self.resolver.resolve_contact(req["restaurant_id"], req["guest_ref"]) or {}
        chat_id = contact.get("telegram_chat_id")
        token = env("GUEST_TELEGRAM_BOT_TOKEN")
        if not chat_id or not token:
            return "failed", "no_contact" if not chat_id else "provider_not_configured", None
        r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat_id, "text": req["message"]}, timeout=10)
        ok = r.status_code == 200 and r.json().get("ok")
        return ("sent", None, str(r.json()["result"]["message_id"])) if ok else ("failed", "provider_error", None)


class HttpChannel:
    """Client for a channel service that implements the contract over HTTP (sms: 8701, call: 8702)."""

    def __init__(self, name: str, base_url: str | None = None, timeout: float = 10.0):
        self.name = name
        default = {"sms": "http://127.0.0.1:8701", "call": "http://127.0.0.1:8702"}.get(name)
        self.base_url = (base_url or env(f"REFILL_{name.upper()}_URL", default) or "").rstrip("/")
        self.timeout = timeout
        self.prices = ChannelPrices()
        # one pooled client: a new client per request costs ~200 ms on Windows (TLS context + connect)
        self._client = httpx.Client(timeout=timeout)

    def _post(self, path: str, body: dict) -> dict:
        r = self._client.post(f"{self.base_url}{path}", json=body)
        r.raise_for_status()
        return r.json()

    def estimate_cost(self, req: dict) -> int:
        try:
            out = self._post("/estimate", req)
            return int(out.get("cost_uzs", out) if isinstance(out, dict) else out)
        except Exception:
            return self.prices.cost(self.name)

    def check(self, req: dict, now: datetime) -> dict:
        try:
            return self._post("/check", {**req, "now": now.isoformat()})
        except Exception as e:
            return {"allowed": False, "reason": f"provider_error: {type(e).__name__}"}

    def send(self, req: dict) -> dict:
        try:
            return self._post("/send", req)
        except Exception as e:
            return result({**req, "channel": self.name}, "failed", f"provider_error: {type(e).__name__}")

    def status(self, request_id: str) -> dict:
        try:
            r = self._client.get(f"{self.base_url}/status/{request_id}")
            r.raise_for_status()
            return r.json()
        except Exception as e:
            return {"request_id": request_id, "status": "failed", "reason": f"provider_error: {type(e).__name__}"}

    def healthy(self) -> bool:
        try:
            return self._client.get(f"{self.base_url}/health", timeout=2).status_code == 200
        except Exception:
            return False


class DryRunHttpFallback(_LocalChannel):
    """Used for sms/call in dry-run when the other session's service is not running."""

    def __init__(self, name: str, **kw):
        self.name = name
        super().__init__(**kw)


_registry: dict[str, object] = {}


def get_channels(dry_run: bool = True) -> dict[str, object]:
    key = f"dry={dry_run}"
    if key in _registry:
        return _registry[key]  # type: ignore[return-value]
    rules = RuleBook()
    chans: dict[str, object] = {"push": PushChannel(rules=rules), "telegram": TelegramChannel(rules=rules)}
    for n in ("sms",):  # the call service (8702) is unused since the Mindbox pivot
        h = HttpChannel(n)
        chans[n] = h if (h.healthy() or not dry_run) else DryRunHttpFallback(n, rules=rules)
    _registry[key] = chans
    return chans


__all__ = ["PushChannel", "TelegramChannel", "HttpChannel", "get_channels", "mask_phone"]
