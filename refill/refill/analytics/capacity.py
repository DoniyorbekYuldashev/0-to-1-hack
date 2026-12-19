"""Kitchen capacity per branch and quiet / peak slots from the forecast."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import db

QUIET_UTIL = 0.50   # hour is "quiet" when forecast < 50% of capacity
PEAK_UTIL = 0.92    # hour is a peak risk when forecast > 92% of capacity
MIN_SLOT_HOURS = 1
SELLABLE = (10, 24)  # never sell 09:00 (kitchen prep)


def capacities(con=None, lookback_days: int = 120) -> dict[str, dict]:
    """Learned capacity = 97.5th percentile of delivered orders per open hour (recent window).

    The manager's override (branches.capacity_override) wins when set.
    """
    hist = db.df(
        f"""
        WITH h AS (
          SELECT branch_id, date_trunc('hour', created_at) ts,
                 sum(CASE WHEN status='delivered' THEN 1 ELSE 0 END) delivered,
                 sum(CASE WHEN cancel_reason='overload' THEN 1 ELSE 0 END) lost
          FROM orders
          WHERE created_at >= (SELECT max(created_at) FROM orders) - INTERVAL {int(lookback_days)} DAY
          GROUP BY 1, 2)
        SELECT h.branch_id, quantile_cont(delivered, 0.975) q975, max(delivered) mx,
               sum(lost) lost, count(*) FILTER (WHERE lost > 0) overload_hours,
               any_value(b.capacity_override) override, any_value(b.name) name
        FROM h JOIN branches b USING (branch_id) GROUP BY 1
        """,
        con=con,
    )
    out = {}
    for r in hist.itertuples():
        learned = int(np.ceil(r.q975))
        override = None if pd.isna(r.override) else int(r.override)
        out[r.branch_id] = {
            "branch_id": r.branch_id, "name": r.name, "learned": learned, "override": override,
            "capacity": override or learned, "max_seen": int(r.mx),
            "lost_orders_recent": int(r.lost), "overload_hours_recent": int(r.overload_hours),
            "lookback_days": lookback_days,
        }
    return out


def set_capacity_override(branch_id: str, capacity: int | None, con=None) -> None:
    db.execute("UPDATE branches SET capacity_override = ? WHERE branch_id = ?", [capacity, branch_id], con=con)


def _runs(hours: list[int]) -> list[tuple[int, int]]:
    """[15,16,17,21] -> [(15,18),(21,22)]"""
    runs, start, prev = [], None, None
    for h in sorted(hours):
        if start is None:
            start = prev = h
        elif h == prev + 1:
            prev = h
        else:
            runs.append((start, prev + 1))
            start = prev = h
    if start is not None:
        runs.append((start, prev + 1))
    return runs


def annotate(fc: pd.DataFrame, caps: dict[str, dict]) -> pd.DataFrame:
    fc = fc.copy()
    fc["capacity"] = fc["branch_id"].map(lambda b: caps[b]["capacity"])
    fc["util"] = np.where(fc["open"], fc["forecast"] / fc["capacity"], np.nan)
    fc["quiet"] = fc["open"] & (fc["util"] < QUIET_UTIL) & fc["ts"].dt.hour.between(SELLABLE[0], SELLABLE[1] - 1)
    fc["peak"] = fc["open"] & (fc["util"] > PEAK_UTIL)
    return fc


def slots(fc: pd.DataFrame) -> dict:
    """Group quiet and peak hours into slots per branch and day."""
    quiet, peaks = [], []
    fc = fc.assign(day=fc["ts"].dt.date, hour=fc["ts"].dt.hour)
    for (b, d), g in fc.groupby(["branch_id", "day"]):
        q = g[g.quiet]
        for a, z in _runs(q.hour.tolist()):
            if z - a < MIN_SLOT_HOURS:
                continue
            sel = g[(g.hour >= a) & (g.hour < z)]
            spare = float((sel.capacity - sel.forecast).sum())
            quiet.append({"branch_id": b, "day": str(d), "from": f"{a:02d}:00", "to": f"{z % 24:02d}:00",
                          "hours": z - a, "forecast_orders": round(float(sel.forecast.sum()), 1),
                          "avg_util": round(float(sel.util.mean()), 2), "spare_orders": round(spare)})
        p = g[g.peak]
        for a, z in _runs(p.hour.tolist()):
            sel = g[(g.hour >= a) & (g.hour < z)]
            excess = float(np.clip(sel.forecast - sel.capacity, 0, None).sum())
            peaks.append({"branch_id": b, "day": str(d), "from": f"{a:02d}:00", "to": f"{z % 24:02d}:00",
                          "max_util": round(float(sel.util.max()), 2), "forecast_orders": round(float(sel.forecast.sum()), 1),
                          "excess_orders": round(excess, 1)})
    quiet.sort(key=lambda s: (s["day"], -s["spare_orders"]))
    peaks.sort(key=lambda s: (s["day"], -s["max_util"]))
    return {"quiet": quiet, "peaks": peaks}
