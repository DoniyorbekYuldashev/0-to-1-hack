"""Eskiz.uz (https://notify.eskiz.uz). Sources and caveats: NOTES.md."""

from __future__ import annotations

import httpx

from ..phone import scrub
from .base import DeliveryReport, Provider, SendReceipt

_DELIVERED = {"DELIVRD", "DELIVERED"}
_FAILED = {"UNDELIV", "UNDELIVERABLE", "EXPIRED", "REJECTED", "REJECTD", "DELETED"}


class EskizProvider(Provider):
    name = "eskiz"
    base_url = "https://notify.eskiz.uz"

    def __init__(
        self,
        email: str,
        password: str,
        sender: str = "4546",
        callback_url: str = "",
        client: httpx.Client | None = None,
    ) -> None:
        if not email or not password:
            raise ValueError("ESKIZ_EMAIL and ESKIZ_PASSWORD are required")
        self._email, self._password = email, password
        self.sender = sender
        self.callback_url = callback_url
        self.client = client or httpx.Client(timeout=15)
        self._token: str | None = None

    def _login(self) -> str:
        response = self.client.post(
            f"{self.base_url}/api/auth/login",
            files={"email": (None, self._email), "password": (None, self._password)},
        )
        response.raise_for_status()
        self._token = response.json()["data"]["token"]
        return self._token

    def send(self, phone: str, text: str, request_id: str, *, ttl_seconds: int | None = None) -> SendReceipt:
        # Eskiz has no TTL or delivery-window parameter.
        fields = {"mobile_phone": phone, "message": text, "from": self.sender}
        if self.callback_url:
            fields["callback_url"] = self.callback_url
        try:
            token = self._token or self._login()
            response = self._post_sms(fields, token)
            if response.status_code == 401:  # expired token: nothing was accepted, safe to repeat
                response = self._post_sms(fields, self._login())
            body = response.json()
        except (httpx.HTTPError, KeyError, ValueError) as error:
            return SendReceipt(ok=False, detail=f"eskiz: {type(error).__name__}")
        if response.status_code >= 300 or not body.get("id") or body.get("status") == "error":
            message = scrub(str(body.get("message", "")))[:200]
            return SendReceipt(ok=False, detail=f"eskiz HTTP {response.status_code}: {message}")
        return SendReceipt(ok=True, provider_ref=str(body["id"]), detail=str(body.get("status", "")))

    def _post_sms(self, fields: dict[str, str], token: str) -> httpx.Response:
        return self.client.post(
            f"{self.base_url}/api/message/sms/send",
            headers={"Authorization": f"Bearer {token}"},
            files={key: (None, value) for key, value in fields.items()},
        )

    @staticmethod
    def parse_callback(payload: dict) -> list[DeliveryReport]:
        # In the callback, "request_id" is Eskiz's id (our provider_ref), not ours.
        ref = payload.get("request_id") or payload.get("user_sms_id")
        raw = str(payload.get("status") or "").upper()
        if not ref or not raw:
            return []
        status = "delivered" if raw in _DELIVERED else "failed" if raw in _FAILED else "sent"
        count = str(payload.get("sms_count") or "")
        return [DeliveryReport(str(ref), status, raw, int(count) if count.isdigit() else None)]
