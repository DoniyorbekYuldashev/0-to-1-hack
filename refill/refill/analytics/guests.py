"""Guest features as of a moment in time (no leakage: only orders before `as_of`)."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from .. import db

FEATURES = [
    "recency_days", "n_orders", "n_30", "n_90", "n_180", "tenure_days", "avg_gap_days", "overdue",
    "aov", "promo_share", "weekend_share", "cancel_share", "spend_180", "basket_margin",
]


def guest_features(as_of: datetime | str, guest_refs: list[str] | None = None, con=None) -> pd.DataFrame:
    as_of = pd.Timestamp(as_of)
    courier = db.scalar("SELECT coalesce(max(courier_cost_uzs), 0) FROM restaurants", con=con) or 0
    flt = ""
    params: list = [as_of] * 6 + [courier, as_of]
    if guest_refs is not None:
        flt = "AND o.guest_ref IN (SELECT guest_ref FROM _gsel)"
    sql = f"""
    SELECT o.guest_ref,
      date_diff('hour', max(o.created_at), ?::TIMESTAMP) / 24.0                      AS recency_days,
      count(*)                                                                         AS n_orders,
      count(*) FILTER (WHERE o.created_at >= ?::TIMESTAMP - INTERVAL 30 DAY)           AS n_30,
      count(*) FILTER (WHERE o.created_at >= ?::TIMESTAMP - INTERVAL 90 DAY)           AS n_90,
      count(*) FILTER (WHERE o.created_at >= ?::TIMESTAMP - INTERVAL 180 DAY)          AS n_180,
      date_diff('hour', min(o.created_at), ?::TIMESTAMP) / 24.0                        AS tenure_days,
      avg(o.subtotal_uzs)                                                              AS aov,
      avg(CASE WHEN o.promo_code IS NOT NULL THEN 1.0 ELSE 0.0 END)                    AS promo_share,
      avg(CASE WHEN dayofweek(o.created_at) IN (0, 6) THEN 1.0 ELSE 0.0 END)           AS weekend_share,
      avg(CASE WHEN o.status = 'cancelled' THEN 1.0 ELSE 0.0 END)                      AS cancel_share,
      sum(o.subtotal_uzs) FILTER (WHERE o.created_at >= ?::TIMESTAMP - INTERVAL 180 DAY) AS spend_180,
      sum(o.subtotal_uzs - o.cost_uzs - ?) / nullif(sum(o.subtotal_uzs), 0)            AS basket_margin
    FROM orders o
    WHERE o.created_at < ?::TIMESTAMP {flt}
    GROUP BY o.guest_ref
    """
    con_ = con or db.connect()
    with db._lock:
        cur = con_.cursor()
        try:
            if guest_refs is not None:
                cur.register("_gsel", pd.DataFrame({"guest_ref": list(guest_refs)}))
            f = cur.execute(sql, params).df()
        finally:
            cur.close()
    if f.empty:
        return f
    f["spend_180"] = f["spend_180"].fillna(0)
    f["avg_gap_days"] = np.where(f.n_orders > 1, f.tenure_days / (f.n_orders - 1).clip(lower=1), np.nan)
    gap = f["avg_gap_days"].fillna(f["avg_gap_days"].median() if f["avg_gap_days"].notna().any() else 30)
    f["overdue"] = f["recency_days"] / gap.clip(lower=1)
    f["basket_margin"] = f["basket_margin"].fillna(0.5)
    return f


def guest_profile(con=None) -> pd.DataFrame:
    """Static guest attributes: consent, language, home branch, opt-outs."""
    return db.df(
        """SELECT guest_ref, home_branch_id, language, consent_push, consent_telegram, consent_sms,
                  consent_call, opted_out_sms, opted_out_call FROM guests""",
        con=con,
    )


def favorite_items(con=None) -> pd.DataFrame:
    """Each guest's most-ordered main dishes (top 3), for offer personalization."""
    return db.df(
        """
        WITH c AS (
          SELECT o.guest_ref, oi.item_id, sum(oi.qty) q
          FROM order_items oi JOIN orders o USING (order_id) JOIN menu_items m USING (item_id)
          WHERE m.category = 'main' GROUP BY 1, 2),
        r AS (SELECT *, row_number() OVER (PARTITION BY guest_ref ORDER BY q DESC, item_id) rk FROM c)
        SELECT guest_ref, list(item_id ORDER BY rk) AS fav_items FROM r WHERE rk <= 3 GROUP BY 1
        """,
        con=con,
    )


def last_contacts(as_of: datetime, days: int = 7, con=None) -> pd.DataFrame:
    """Promo contacts per guest in the last N days (for frequency caps and message fatigue)."""
    return db.df(
        """SELECT guest_ref, count(*) n_contacts, max(event_at) last_contact,
                  list(DISTINCT channel) channels
           FROM outreach_events
           WHERE status NOT IN ('blocked', 'failed') AND event_at >= ?::TIMESTAMP - to_days(?) AND event_at < ?::TIMESTAMP
           GROUP BY 1""",
        [pd.Timestamp(as_of), days, pd.Timestamp(as_of)],
        con=con,
    )


def segment(f: pd.DataFrame) -> pd.Series:
    """Human segment labels used in briefs."""
    vip_cut = f["spend_180"].quantile(0.9) if len(f) else 0
    seg = np.select(
        [
            (f.spend_180 >= vip_cut) & (f.overdue > 1.5),
            f.recency_days <= 21,
            (f.recency_days > 21) & (f.recency_days <= 120),
            f.recency_days > 120,
        ],
        ["vip_at_risk", "active", "sleeping", "lost"],
        default="active",
    )
    return pd.Series(seg, index=f.index)
