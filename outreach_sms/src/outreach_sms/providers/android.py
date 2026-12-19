"""SMS Gateway for Android (sms-gate.app), local server mode: the SMS leaves from the phone's own SIM.

For testing on your own numbers until a Delever or restaurant account exists, not for campaigns.
"""

from __future__ import annotations

import httpx

from ..phone import scrub
from .base import Provider, SendReceipt, message_id


class AndroidGatewayProvider(Provider):
    name = "android"

    def __init__(self, base_url: str, user: str, password: str, client: httpx.Client | None = None) -> None:
        if not base_url or not user or not password:
            raise ValueError("ANDROID_SMS_URL, ANDROID_SMS_USER and ANDROID_SMS_PASSWORD are required")
        self.base_url = base_url.rstrip("/")
        if "://" not in self.base_url:
            self.base_url = "http://" + self.base_url
        self._auth = (user, password)
        # The phone is on the local network: never go through a system proxy.
        self.client = client or httpx.Client(timeout=15, trust_env=False)

    def send(self, phone: str, text: str, request_id: str, *, ttl_seconds: int | None = None) -> SendReceipt:
        ref = message_id(request_id)
        body: dict = {"id": ref, "textMessage": {"text": text}, "phoneNumbers": [f"+{phone}"]}
        if ttl_seconds:
            body["ttl"] = ttl_seconds
        try:
            response = self.client.post(f"{self.base_url}/message", json=body, auth=self._auth)
        except httpx.HTTPError as error:
            return SendReceipt(ok=False, detail=f"android: {type(error).__name__}")
        if not response.is_success:
            return SendReceipt(
                ok=False, detail=f"android HTTP {response.status_code}: {scrub(response.text)[:200]}"
            )
        return SendReceipt(ok=True, provider_ref=ref, detail="accepted by the phone")

    def state(self, ref: str) -> str | None:
        """Pending, Processed, Sent, Delivered or Failed; None if the phone does not say."""
        try:
            response = self.client.get(f"{self.base_url}/message/{ref}", auth=self._auth)
            response.raise_for_status()
            return response.json().get("state")
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
