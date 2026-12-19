"""Peak shaving: move part of an overloaded peak to shoulder hours with a pre-order offer.

Expected overflow per hour = E[max(0, demand - capacity)] under the forecast distribution (normal approx.).
Overflow turns into lost orders (cancellations) and slow delivery. We pick guests who habitually order in
the peak window, offer them a small discount to pre-order for a shoulder hour with spare capacity, and
compare before / after.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..config import ChannelPrices
from .guests import guest_profile

ACCEPT_RATE = 0.30      # assumption: share of targeted peak orderers who accept a pre-order slot
SHIFT_DISCOUNT = 10
TARGET_UTIL = 0.85
SHOULDER_MAX_UTIL = 0.80
MIN_EXP_PEAK_ORDER = 0.05  # only habitual peak orderers: P(order today in the peak) >= 5%
MAX_GUESTS_PER_BRANCH = 800


def _norm_pdf(z):
    return np.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


def _norm_cdf(z):
    return 0.5 * (1 + np.vectorize(math.erf)(z / math.sqrt(2)))


def expected_overflow(mu: np.ndarray, sd: np.ndarray, cap: np.ndarray) -> np.ndarray:
    sd = np.maximum(sd, 1e-6)
    z = (mu - cap) / sd
    return np.maximum((mu - cap) * _norm_cdf(z) + sd * _norm_pdf(z), 0)


def loss_rate(con=None) -> float:
    """Share of overflow that became cancelled orders in history (fallback 0.5)."""
    r = db.df(
        """WITH h AS (SELECT branch_id, date_trunc('hour', created_at) ts, count(*) n,
                    sum(CASE WHEN cancel_reason='overload' THEN 1 ELSE 0 END) lost
                    FROM orders GROUP BY 1,2),
           c AS (SELECT branch_id, quantile_cont(n - lost, 0.975) cap FROM h GROUP BY 1)
           SELECT sum(lost) lost, sum(greatest(n - cap, 0)) over_ FROM h JOIN c USING (branch_id)""",
        con=con,
    )
    lost, over = float(r.lost[0] or 0), float(r.over_[0] or 0)
    return min(max(lost / over, 0.2), 0.9) if over > 0 else 0.5


def peak_guests(branch_id: str, weekend: bool, peak_from: int, peak_to: int, as_of: datetime, con=None) -> pd.DataFrame:
    """Guests of this branch who usually order in the peak window on this kind of day."""
    wk = "(dayofweek(created_at) IN (0, 6))"
    return db.df(
        f"""
        SELECT guest_ref,
               count(*) FILTER (WHERE {wk} = ?) n_same_daytype,
               avg(CASE WHEN hour(created_at) >= ? AND hour(created_at) < ? THEN 1.0 ELSE 0.0 END)
                   FILTER (WHERE {wk} = ?) peak_share,
               count(*) FILTER (WHERE created_at >= ?::TIMESTAMP - INTERVAL 90 DAY) n_90,
               avg(subtotal_uzs) aov
        FROM orders
        WHERE branch_id = ? AND created_at < ?::TIMESTAMP
        GROUP BY 1 HAVING count(*) FILTER (WHERE {wk} = ?) >= 2
        """,
        [weekend, peak_from, peak_to, weekend, as_of, branch_id, as_of, weekend],
        con=con,
    )


def plan(fc: pd.DataFrame, dispersion: float, day: date, as_of: datetime, margin: float, con=None) -> dict:
    """fc: annotated forecast (capacity, util) for all branches; returns before/after per branch."""
    lr = loss_rate(con)
    prices = ChannelPrices()
    prof = guest_profile(con).set_index("guest_ref")
    out = {"day": str(day), "loss_rate": round(lr, 2), "accept_rate_assumption": ACCEPT_RATE,
           "discount_pct": SHIFT_DISCOUNT, "branches": [], "totals": {}}
    tot = {"guests": 0, "shifted": 0.0, "lost_avoided": 0.0, "value_uzs": 0, "cost_uzs": 0}
    day_fc = fc[fc.ts.dt.date == day]
    weekend = pd.Timestamp(day).day_of_week >= 5
    for b, g in day_fc.groupby("branch_id"):
        g = g.sort_values("ts")
        g = g[g.open].copy()
        hours = g.ts.dt.hour.to_numpy()
        mu = g.forecast.to_numpy()
        cap = g.capacity.to_numpy().astype(float)
        sd = np.sqrt(dispersion * np.maximum(mu, 0.1))
        over_before = expected_overflow(mu, sd, cap)
        peak = (mu / cap > TARGET_UTIL) | (over_before > 0.5)
        if not peak.any():
            out["branches"].append({"branch_id": b, "peak": None, "hours": _curve(hours, mu, mu, cap)})
            continue
        ph = hours[peak]
        p_from, p_to = int(ph.min()), int(ph.max()) + 1
        excess = float(np.clip(mu[peak] - TARGET_UTIL * cap[peak], 0, None).sum())
        sh_mask = (hours >= p_from - 3) & (hours < p_from) & (mu / cap < SHOULDER_MAX_UTIL)
        spare = float(np.clip(SHOULDER_MAX_UTIL * cap[sh_mask] - mu[sh_mask], 0, None).sum())
        target = min(excess, spare)
        cand = peak_guests(b, weekend, p_from, p_to, as_of, con)
        cand = cand[cand.peak_share >= 0.5].copy()
        cand["p_today"] = np.clip(cand.n_90 / 90.0 * (1.15 if weekend else 1.0), 0, 0.9)
        cand["exp_peak_orders"] = cand.p_today * cand.peak_share
        cand = cand.join(prof[["consent_push", "consent_telegram", "consent_sms"]], on="guest_ref")
        cand = cand[cand.consent_push.fillna(False) | cand.consent_telegram.fillna(False) | cand.consent_sms.fillna(False)]
        cand = cand[cand.exp_peak_orders >= MIN_EXP_PEAK_ORDER]
        cand = cand.sort_values("exp_peak_orders", ascending=False).head(MAX_GUESTS_PER_BRANCH)
        cum = (cand.exp_peak_orders * ACCEPT_RATE).cumsum().to_numpy()
        n_take = min(int(np.searchsorted(cum, target) + 1), len(cand)) if target > 0 and len(cand) else 0
        sel = cand.iloc[:n_take]
        shifted = float(min(cum[n_take - 1], target)) if n_take else 0.0
        mu_after = mu.copy()
        if shifted > 0:
            pk_ex = np.clip(mu - TARGET_UTIL * cap, 0, None) * peak
            mu_after -= shifted * pk_ex / pk_ex.sum()
            room = np.clip(SHOULDER_MAX_UTIL * cap - mu, 0, None) * sh_mask
            mu_after += shifted * room / room.sum()
        over_after = expected_overflow(mu_after, sd, cap)
        lost_avoided = float((over_before - over_after).sum() * lr)
        aov = float(sel.aov.mean()) if len(sel) else 0.0
        channel = np.where(sel.consent_telegram.fillna(False), "telegram",
                           np.where(sel.consent_push.fillna(False), "push", "sms"))
        ch_cost = int(sum(prices.cost(c) for c in channel))
        disc_cost = int(shifted * aov * SHIFT_DISCOUNT / 100)
        value = int(lost_avoided * aov * margin)
        mins_before = float(np.mean(34 + 70 * np.clip(mu[peak] / cap[peak] - 0.8, 0, None)))
        mins_after = float(np.mean(34 + 70 * np.clip(mu_after[peak] / cap[peak] - 0.8, 0, None)))
        shoulder_hours = hours[sh_mask]
        br = {
            "branch_id": b, "peak": f"{p_from:02d}:00-{p_to:02d}:00",
            "shoulder": f"{int(shoulder_hours.min()):02d}:00-{int(shoulder_hours.max()) + 1:02d}:00" if len(shoulder_hours) else None,
            "excess_orders": round(excess, 1), "spare_shoulder_orders": round(spare, 1),
            "expected_lost_before": round(float(over_before.sum() * lr), 1),
            "expected_lost_after": round(float(over_after.sum() * lr), 1),
            "guests_to_offer": int(len(sel)), "expected_shifted_orders": round(shifted, 1),
            "lost_orders_avoided": round(lost_avoided, 1),
            "peak_delivery_minutes_before": round(mins_before), "peak_delivery_minutes_after": round(mins_after),
            "value_uzs": value, "cost_uzs": disc_cost + ch_cost, "net_uzs": value - disc_cost - ch_cost,
            "channels": {c: int((channel == c).sum()) for c in set(channel.tolist())},
            "guest_refs": sel.guest_ref.head(2000).tolist(),
            "hours": _curve(hours, mu, mu_after, cap),
        }
        out["branches"].append(br)
        tot["guests"] += br["guests_to_offer"]
        tot["shifted"] += shifted
        tot["lost_avoided"] += lost_avoided
        tot["value_uzs"] += value
        tot["cost_uzs"] += disc_cost + ch_cost
    tot["net_uzs"] = tot["value_uzs"] - tot["cost_uzs"]
    tot["shifted"] = round(tot["shifted"], 1)
    tot["lost_avoided"] = round(tot["lost_avoided"], 1)
    out["totals"] = tot
    return out


def _curve(hours, before, after, cap) -> list[dict]:
    return [{"hour": int(h), "before": round(float(b), 1), "after": round(float(a), 1), "capacity": int(c)}
            for h, b, a, c in zip(hours, before, after, cap)]


def best_day(fc: pd.DataFrame, dispersion: float) -> date:
    """Day in the forecast window with the largest expected overflow."""
    f = fc[fc.open].copy()
    sd = np.sqrt(dispersion * np.maximum(f.forecast.to_numpy(), 0.1))
    f["over"] = expected_overflow(f.forecast.to_numpy(), sd, f.capacity.to_numpy().astype(float))
    return f.groupby(f.ts.dt.date)["over"].sum().idxmax()
