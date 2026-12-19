"""Step 1: find lapsed guests by their OWN rhythm, not a fixed "30 days silent" rule.

Per guest (orders before `as_of`, one order per day counted once):
  n_orders, median gap between orders, regularity (coefficient of variation of the gaps),
  recency (days since the last order) and overdue = recency / median gap.
Lapsed = at least `min_orders` orders, silent for >= `overdue_x` x their own median gap (and >= `min_days`),
but not longer than `max_days` (long-lost guests are a different problem).

Lapse type:
  abrupt = the last gaps before the silence were on the guest's usual rhythm, then sudden silence;
  fading = the last gaps had already grown (>= `fading_ratio` x the earlier median gap).
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from .. import db

LATE_MINUTES = 60


def rhythm(as_of: datetime, con=None) -> pd.DataFrame:
    """Rhythm features for every guest with 2+ order days."""
    o = db.df(
        """SELECT guest_ref, CAST(created_at AS DATE) AS d FROM orders
           WHERE created_at < ?::TIMESTAMP GROUP BY 1, 2 ORDER BY 1, 2""",
        [pd.Timestamp(as_of)], con=con)
    if o.empty:
        return pd.DataFrame()
    o["d"] = pd.to_datetime(o["d"])
    o["gap"] = o.groupby("guest_ref")["d"].diff().dt.days
    o["k_end"] = o.groupby("guest_ref").cumcount(ascending=False)  # 0 = last order day
    gaps = o.dropna(subset=["gap"])
    g = gaps.groupby("guest_ref")["gap"]
    out = pd.DataFrame({
        "median_gap": g.median(),
        "mean_gap": g.mean(),
        "std_gap": g.std(ddof=0),
    })
    # last two gaps before the silence vs the guest's earlier rhythm
    recent = gaps[gaps.k_end < 2].groupby("guest_ref")["gap"].mean()
    earlier = gaps[gaps.k_end >= 2].groupby("guest_ref")["gap"].median()
    out["recent_gap"] = recent
    out["earlier_gap"] = earlier
    last = o.groupby("guest_ref")["d"].agg(["max", "count"]).rename(columns={"max": "last_day", "count": "n_orders"})
    out = last.join(out, how="inner").reset_index()
    out["gap_cv"] = out.std_gap / out.mean_gap.clip(lower=1)
    out["recency_days"] = (pd.Timestamp(as_of).normalize() - out.last_day).dt.days
    out["overdue"] = out.recency_days / out.median_gap.clip(lower=1)
    out["recent_gap_ratio"] = out.recent_gap / out.earlier_gap.fillna(out.median_gap).clip(lower=1)
    return out


def find_lapsed(as_of: datetime, *, min_orders: int = 4, overdue_x: float = 3.0, min_days: int = 14,
                max_days: int = 180, fading_ratio: float = 1.75, con=None) -> pd.DataFrame:
    r = rhythm(as_of, con=con)
    if r.empty:
        return r
    lapsed = r[(r.n_orders >= min_orders) & (r.overdue >= overdue_x) & (r.recency_days >= min_days)
               & (r.recency_days <= max_days)].copy()
    lapsed["lapse_type"] = np.where(lapsed.recent_gap_ratio >= fading_ratio, "fading", "abrupt")

    prof = db.df(
        """SELECT g.guest_ref, g.home_branch_id, b.name AS home_branch, g.language, g.consent_sms, g.consent_call,
                  g.opted_out_sms, g.opted_out_call
           FROM guests g LEFT JOIN branches b ON b.branch_id = g.home_branch_id""", con=con)
    money = db.df(
        f"""SELECT guest_ref, avg(subtotal_uzs) AS aov, sum(subtotal_uzs) AS spend_total,
                   sum(subtotal_uzs - cost_uzs) / nullif(sum(subtotal_uzs), 0) AS food_margin,
                   max(created_at) AS last_order_at,
                   arg_max(CASE WHEN cancel_reason IS NOT NULL OR coalesce(delivery_minutes, 0) >= {LATE_MINUTES}
                                THEN 1 ELSE 0 END, created_at) = 1 AS last_order_bad,
                   arg_max(branch_id, created_at) AS last_branch_id
            FROM orders WHERE created_at < ?::TIMESTAMP GROUP BY 1""", [pd.Timestamp(as_of)], con=con)
    fav = db.df(
        """WITH c AS (SELECT o.guest_ref, m.name, sum(oi.qty) q
                      FROM order_items oi JOIN orders o USING (order_id) JOIN menu_items m USING (item_id)
                      WHERE m.category = 'main' AND o.created_at < ?::TIMESTAMP GROUP BY 1, 2)
           SELECT guest_ref, arg_max(name, q) AS fav_dish FROM c GROUP BY 1""", [pd.Timestamp(as_of)], con=con)
    lapsed = lapsed.merge(prof, on="guest_ref", how="left").merge(money, on="guest_ref", how="left") \
                   .merge(fav, on="guest_ref", how="left")
    for c in ("consent_sms", "consent_call", "opted_out_sms", "opted_out_call", "last_order_bad"):
        lapsed[c] = lapsed[c].fillna(False).astype(bool)
    lapsed["language"] = lapsed["language"].fillna("uz_latn")
    return lapsed.sort_values("spend_total", ascending=False).reset_index(drop=True)


def segment_counts(lapsed: pd.DataFrame) -> dict:
    if lapsed.empty:
        return {"total": 0}
    out = {"total": int(len(lapsed))}
    for seg, grp in lapsed.groupby("lapse_type"):
        out[seg] = {
            "guests": int(len(grp)),
            "median_orders": float(grp.n_orders.median()),
            "median_gap_days": float(grp.median_gap.median()),
            "median_silent_days": float(grp.recency_days.median()),
            "median_overdue_x": round(float(grp.overdue.median()), 1),
            "sms_reachable": int((grp.consent_sms & ~grp.opted_out_sms).sum()),
            "call_reachable": int((grp.consent_call & ~grp.opted_out_call).sum()),
        }
    return out
