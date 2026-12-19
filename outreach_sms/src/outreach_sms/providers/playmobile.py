"""PlayMobile SMS-Broker API (playmobile.uz/wp-content/uploads/2022/08/http.pdf)."""

from __future__ import annotations

import httpx

from ..phone import scrub
from .base import DeliveryReport, Provider, SendReceipt, message_id

# The spec does not list status values, so these are assumptions (see NOTES.md).
_DELIVERED = {"delivered"}
_FAILED = {"notdelivered", "undelivered", "rejected", "failed", "expired"}


class PlayMobileProvider(Provider):
    name = "playmobile"

    def __init__(
        self,
        base_url: str,
        login: str,
        password: str,
        sender: str,
        client: httpx.Client | None = None,
    ) -> None:
        if not base_url or not login or not password:
            raise ValueError("PLAYMOBILE_BASE_URL, PLAYMOBILE_LOGIN and PLAYMOBILE_PASSWORD are required")
        self.base_url = base_url.rstrip("/")
        self.sender = sender
        self._auth = (login, password)
        self.client = client or httpx.Client(timeout=15)

    def send(self, phone: str, text: str, request_id: str, *, ttl_seconds: int | None = None) -> SendReceipt:
        ref = message_id(request_id)
        sms: dict = {"originator": self.sender, "content": {"text": text}}
        if ttl_seconds:
            sms["ttl"] = str(ttl_seconds)  # undelivered messages expire when the window closes
        body = {"messages": [{"recipient": phone, "message-id": ref, "sms": sms}]}
        try:
            response = self.client.post(f"{self.base_url}/send", json=body, auth=self._auth)
        except httpx.HTTPError as error:
            return SendReceipt(ok=False, detail=f"playmobile: {type(error).__name__}")
        if response.status_code == 200:
            return SendReceipt(ok=True, provider_ref=ref, detail="request received")
        try:
            error_body = response.json()
            reason = f"{error_body.get('error_code')} {error_body.get('error_description')}"
        except (ValueError, AttributeError):
            reason = ""
        return SendReceipt(ok=False, detail=f"playmobile HTTP {response.status_code}: {scrub(reason)[:200]}")

    @staticmethod
    def parse_callback(payload: dict) -> list[DeliveryReport]:
        reports = []
        for item in payload.get("messages") or []:
            if not isinstance(item, dict) or not item.get("message-id") or not item.get("status"):
                continue
            raw = str(item["status"])
            key = raw.lower().replace(" ", "").replace("_", "").replace("-", "")
            status = "delivered" if key in _DELIVERED else "failed" if key in _FAILED else "sent"
            reports.append(DeliveryReport(str(item["message-id"]), status, raw))
        return reports
