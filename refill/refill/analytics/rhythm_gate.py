"""Who + when: each guest's own order rhythm gates and times the offer (research top 3, #2).

Reuses `winback.lapse.rhythm` (median gap between order days, recency, overdue ratio). Adds:
- shrinkage: a guest with fewer than 3 gaps gets a gap pulled toward the venue median (K=2 pseudo-gaps); a guest
  with one order day gets the venue median;
- three states: on_rhythm (overdue < 1.5x: they will likely order anyway, no discount), overdue (1.5x..8x and
  silent <= 180 days: the persuadable window), likely_gone (>= 8x or > 180 days). Thresholds were checked on
  the simulator's hidden truth (`refill validate --sim` prints true uplift per state);
- timing: due day = last order + own gap (today if already overdue), at the guest's usual order hour minus 2 h,
  clipped to 09:00-17:30 Asia/Tashkent (advertising window 09:00-18:00).

The Delever trigger "silent 30 days" treats a 4-day guest and a 30-day guest the same; this gate does not.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from .. import db
from ..winback.lapse import rhythm

ON_RHYTHM_MAX = 1.5
GONE_MIN = 8.0
GONE_DAYS = 180
SHRINK_K = 2.0


def states(as_of: datetime, guest_refs: list[str] | None = None, con=None) -> pd.DataFrame:
    as_of = pd.Timestamp(as_of)
    r = rhythm(as_of, con=con)
    base = db.df(
        """SELECT guest_ref, count(DISTINCT CAST(created_at AS DATE)) AS n_days, max(created_at) AS last_at,
                  mode(hour(created_at)) AS usual_hour
           FROM orders WHERE created_at < ?::TIMESTAMP GROUP BY 1""", [as_of], con=con)
    if base.empty:
        return base
    venue_gap = float(r["median_gap"].median()) if len(r) else 30.0
    g = base.merge(r[["guest_ref", "median_gap"]] if len(r) else pd.DataFrame(columns=["guest_ref", "median_gap"]),
                   on="guest_ref", how="left")
    n_gaps = (g["n_days"] - 1).clip(lower=0).astype(float)
    own = g["median_gap"].astype(float)
    shrunk = (n_gaps * own.fillna(venue_gap) + SHRINK_K * venue_gap) / (n_gaps + SHRINK_K)
    g["gap_days"] = np.where(n_gaps >= 3, own, shrunk).clip(min=1.0)
    g["recency_days"] = (as_of.normalize() - pd.to_datetime(g["last_at"]).dt.normalize()).dt.days.astype(float)
    g["overdue_x"] = g["recency_days"] / g["gap_days"]
    g["state"] = np.select(
        [g.overdue_x < ON_RHYTHM_MAX, (g.overdue_x >= GONE_MIN) | (g.recency_days > GONE_DAYS)],
        ["on_rhythm", "likely_gone"], default="overdue")
    due = pd.to_datetime(g["last_at"]).dt.normalize() + pd.to_timedelta(g["gap_days"].round(), unit="D")
    g["due_day"] = due.where(due > as_of.normalize(), as_of.normalize()).dt.date
    hour = (g["usual_hour"].fillna(19).astype(int) - 2).clip(9, 17)
    g["send_at"] = [f"{d} {h:02d}:30" for d, h in zip(g["due_day"], hour)]
    g["venue_gap_days"] = venue_gap
    out = g[["guest_ref", "n_days", "gap_days", "recency_days", "overdue_x", "state", "due_day", "send_at",
             "usual_hour", "venue_gap_days"]]
    if guest_refs is not None:
        out = out[out.guest_ref.isin(set(guest_refs))]
    return out.reset_index(drop=True)


def reason(row) -> str:
    """One line for the brief / explain_guest, e.g. 'usually every 6 days, now 19 -> 3.2x overdue'."""
    st = {"on_rhythm": "on rhythm: no discount needed", "overdue": "overdue: offer window",
          "likely_gone": "likely gone: a coupon rarely helps"}[row["state"]]
    return (f"usually every {row['gap_days']:.0f} days, now {row['recency_days']:.0f} -> {row['overdue_x']:.1f}x "
            f"({st}; send {row['send_at']})")


def summary(as_of: datetime, con=None) -> dict:
    s = states(as_of, con=con)
    if s.empty:
        return {"guests": 0}
    return {"as_of": str(pd.Timestamp(as_of).date()), "guests": int(len(s)),
            "venue_median_gap_days": round(float(s.venue_gap_days.iloc[0]), 1),
            "states": {k: int(v) for k, v in s.state.value_counts().items()},
            "thresholds": {"on_rhythm_below_x": ON_RHYTHM_MAX, "likely_gone_from_x": GONE_MIN,
                           "likely_gone_after_days": GONE_DAYS}}
