"""Provider interface."""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass


def message_id(request_id: str) -> str:
    """Unique per request and at most 20 characters, as PlayMobile requires."""
    return "qyt" + hashlib.sha256(request_id.encode()).hexdigest()[:17]


@dataclass
class SendReceipt:
    ok: bool
    provider_ref: str | None = None
    detail: str = ""


@dataclass
class DeliveryReport:
    provider_ref: str
    status: str  # "sent" | "delivered" | "failed"
    detail: str = ""
    segments: int | None = None


class Provider(ABC):
    name: str

    @abstractmethod
    def send(self, phone: str, text: str, request_id: str, *, ttl_seconds: int | None = None) -> SendReceipt:
        """Send one SMS to `phone` (998XXXXXXXXX). Never retries a send that may have gone out."""
