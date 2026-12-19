"""Tashkent calendar: Uzbek holidays, Ramadan and iftar time, day types.

Used by both the simulator (to generate demand) and the forecaster (as features),
so real Delever data gets the same calendar features.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import holidays
import numpy as np
import pandas as pd

# Ramadan windows (first fasting day, last fasting day). Eid al-Fitr is the day after.
RAMADAN = {
    2025: (date(2025, 3, 1), date(2025, 3, 29)),
    2026: (date(2026, 2, 19), date(2026, 3, 19)),
    2027: (date(2027, 2, 8), date(2027, 3, 9)),
}

# Approximate Tashkent sunset (iftar) hour as a float, linearly interpolated inside each Ramadan.
IFTAR_EDGES = {
    2025: (18.6, 19.15),
    2026: (18.2, 18.75),
    2027: (17.95, 18.6),
}

BIG_HOLIDAYS = {"New Year's Day", "Nowruz", "Eid al-Fitr", "Eid al-Adha", "Independence Day"}


@lru_cache(maxsize=8)
def _uz_holidays(year: int) -> dict[date, str]:
    return dict(holidays.country_holidays("UZ", years=[year], language="en_US").items())


def holiday_name(d: date) -> str | None:
    return _uz_holidays(d.year).get(d)


def holiday_strength(d: date) -> float:
    """0 = normal day, 1 = ordinary day off, 2 = big holiday. New Year's Eve counts as big."""
    if d.month == 12 and d.day == 31:
        return 2.0
    name = holiday_name(d)
    if not name:
        return 0.0
    base = name.replace(" (observed)", "")
    return 2.0 if base in BIG_HOLIDAYS else 1.0


def ramadan_day(d: date) -> int:
    """Day number inside Ramadan (1..30) or 0 outside."""
    win = RAMADAN.get(d.year)
    if not win or not (win[0] <= d <= win[1]):
        return 0
    return (d - win[0]).days + 1


def iftar_hour(d: date) -> float | None:
    win = RAMADAN.get(d.year)
    rd = ramadan_day(d)
    if not rd or not win:
        return None
    a, b = IFTAR_EDGES[d.year]
    n = (win[1] - win[0]).days or 1
    return a + (b - a) * (rd - 1) / n


def calendar_features(hours: pd.DatetimeIndex | pd.Series) -> pd.DataFrame:
    """Feature frame for a sequence of local hourly timestamps."""
    ts = pd.DatetimeIndex(hours)
    days = ts.normalize()
    uniq = pd.DatetimeIndex(days.unique())
    hol = {d: holiday_strength(d.date()) for d in uniq}
    ram = {d: ramadan_day(d.date()) for d in uniq}
    ift = {d: (iftar_hour(d.date()) or np.nan) for d in uniq}
    out = pd.DataFrame(index=range(len(ts)))
    out["hour"] = ts.hour
    out["dow"] = ts.day_of_week
    out["is_weekend"] = (ts.day_of_week >= 5).astype(int)
    out["month"] = ts.month
    doy = ts.day_of_year.to_numpy()
    out["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    out["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    out["holiday"] = [hol[d] for d in days]
    # day before a big holiday (shopping / party orders)
    out["pre_holiday"] = [holiday_strength((d + timedelta(days=1)).date()) for d in days]
    out["ramadan"] = [1 if ram[d] else 0 for d in days]
    ih = np.array([ift[d] for d in days], dtype=float)
    rel = ts.hour.to_numpy() - ih
    out["hours_from_iftar"] = np.where(np.isnan(rel), 99.0, rel)
    return out
