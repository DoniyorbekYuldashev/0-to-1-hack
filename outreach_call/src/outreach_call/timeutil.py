"""Time helpers: everything is Asia/Tashkent."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

TASHKENT = ZoneInfo("Asia/Tashkent")


def now_tashkent() -> datetime:
    return datetime.now(TASHKENT)


def parse_time(value: object) -> datetime | None:
    """ISO string or datetime -> aware datetime in Tashkent. Naive values are taken as Tashkent time."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str):
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise TypeError(f"not a time: {type(value).__name__}")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=TASHKENT)
    return moment.astimezone(TASHKENT)


def iso(moment: datetime) -> str:
    return moment.astimezone(TASHKENT).isoformat(timespec="seconds")
