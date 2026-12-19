from datetime import datetime

import pytest

from outreach_sms.channel import Channel
from outreach_sms.config import Settings
from outreach_sms.messages import TASHKENT
from outreach_sms.providers import FakeProvider
from outreach_sms.store import Store

FAKE_PHONE = "+998000000077"


def at(hhmm: str, day: int = 19) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return datetime(2026, 12, day, hour, minute, tzinfo=TASHKENT)


class Clock:
    def __init__(self) -> None:
        self.now = at("14:00")

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def make_channel(clock):
    def make(store: Store | None = None, provider=None, resolver=None, **settings) -> Channel:
        return Channel(
            Settings(db_path=":memory:", **settings),
            store=store or Store(),
            provider=provider,
            resolver=resolver,
            clock=clock,
        )

    return make


@pytest.fixture
def channel(make_channel) -> Channel:
    return make_channel()


@pytest.fixture
def live(make_channel):
    """A live-mode channel wired to stubs: nothing leaves the machine."""
    provider = FakeProvider()
    channel = make_channel(
        provider=provider, resolver=lambda restaurant_id, guest_ref: {"phone": FAKE_PHONE}, dry_run=False
    )
    channel.stub = provider
    return channel


@pytest.fixture
def request_():
    def make(request_id: str = "r1", guest_ref: str = "g1", **changes) -> dict:
        base = {
            "request_id": request_id,
            "restaurant_id": "rest-1",
            "campaign_id": "c1",
            "variant": "A",
            "guest_ref": guest_ref,
            "channel": "sms",
            "language": "uz_latn",
            "message": "Rayhon: osh -15%! Rad etish: STOP",
            "offer": None,
            "send_at": "2026-12-19T14:00:00+05:00",
            "consent": {"sms": True, "call": False},
            "dry_run": True,
        }
        return {**base, **changes}

    return make
