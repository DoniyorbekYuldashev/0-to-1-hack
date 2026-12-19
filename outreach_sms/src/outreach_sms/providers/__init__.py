"""SMS providers."""

from __future__ import annotations

from ..config import Settings
from .android import AndroidGatewayProvider
from .base import DeliveryReport, Provider, SendReceipt
from .eskiz import EskizProvider
from .fake import FakeProvider
from .playmobile import PlayMobileProvider

__all__ = [
    "AndroidGatewayProvider",
    "DeliveryReport",
    "EskizProvider",
    "FakeProvider",
    "PlayMobileProvider",
    "Provider",
    "SendReceipt",
    "make_provider",
    "parse_callback",
]


def make_provider(settings: Settings) -> Provider:
    """The real provider for live mode. Raises ValueError if its keys are missing."""
    if settings.provider == "android":
        return AndroidGatewayProvider(
            settings.android_url, settings.android_user, settings.android_password
        )
    if settings.provider == "playmobile":
        return PlayMobileProvider(
            settings.playmobile_base_url,
            settings.playmobile_login,
            settings.playmobile_password,
            settings.sender,
        )
    callback_url = ""
    if settings.public_base_url:
        secret = f"/{settings.callback_secret}" if settings.callback_secret else ""
        callback_url = f"{settings.public_base_url}/events{secret}"
    return EskizProvider(settings.eskiz_email, settings.eskiz_password, settings.sender, callback_url)


def parse_callback(payload: dict) -> list[DeliveryReport]:
    """Delivery reports from either provider's callback body."""
    if isinstance(payload.get("messages"), list):
        return PlayMobileProvider.parse_callback(payload)
    return EskizProvider.parse_callback(payload)
