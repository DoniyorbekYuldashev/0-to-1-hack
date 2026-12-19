from __future__ import annotations

import copy
from datetime import datetime

import pytest

from outreach_call.channel import CallChannel
from outreach_call.config import Settings
from outreach_call.store import Store
from outreach_call.timeutil import TASHKENT

BASE_REQUEST = {
    "request_id": "r-1",
    "restaurant_id": "demo-restaurant",
    "campaign_id": "winback",
    "variant": "A",
    "guest_ref": "g-1",
    "channel": "call",
    "language": "uz_latn",
    "message": "bring back a regular",
    "offer": {
        "promo_code": "QYT-7F3K",
        "discount_pct": 15,
        "dish": "Choyxona palov",
        "valid_from": "2026-12-19T15:00:00+05:00",
        "valid_to": "2026-12-19T17:00:00+05:00",
    },
    "send_at": "2026-12-19T14:30:00+05:00",
    "consent": {"sms": True, "call": True},
    "dry_run": True,
}


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment

    def set(self, iso: str) -> None:
        self.moment = datetime.fromisoformat(iso).astimezone(TASHKENT)


@pytest.fixture
def clock() -> Clock:
    return Clock(datetime(2026, 12, 19, 14, 30, tzinfo=TASHKENT))


@pytest.fixture
def make_channel(clock, tmp_path):
    def make(**overrides) -> CallChannel:
        overrides.setdefault("db_path", str(tmp_path / "call.sqlite3"))  # keeps logs/caches out of data/
        overrides.setdefault("insight_llm", "off")  # tests never call the real Claude API
        settings = Settings(llm_mode="off", **overrides)
        return CallChannel(settings, store=Store(":memory:"), clock=clock)

    return make


@pytest.fixture
def channel(make_channel) -> CallChannel:
    return make_channel()


@pytest.fixture
def req():
    def make(**changes) -> dict:
        data = copy.deepcopy(BASE_REQUEST)
        for key, value in changes.items():
            data[key] = value
        return data

    return make
