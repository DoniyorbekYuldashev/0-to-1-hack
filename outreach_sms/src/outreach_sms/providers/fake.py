"""Dry-run provider: records what would be sent, sends nothing."""

from __future__ import annotations

from ..phone import mask_phone
from .base import Provider, SendReceipt


class FakeProvider(Provider):
    name = "fake"

    def __init__(self, fail_with: str | None = None) -> None:
        self.sent: list[dict] = []
        self.fail_with = fail_with

    def send(self, phone: str, text: str, request_id: str, *, ttl_seconds: int | None = None) -> SendReceipt:
        if self.fail_with:
            return SendReceipt(ok=False, detail=self.fail_with)
        self.sent.append(
            {"to": mask_phone(phone), "text": text, "request_id": request_id, "ttl_seconds": ttl_seconds}
        )
        return SendReceipt(ok=True, provider_ref=f"fake-{request_id}", detail=f"to {mask_phone(phone)}")
