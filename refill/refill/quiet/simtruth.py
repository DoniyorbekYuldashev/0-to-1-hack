"""Simulator only: the hidden truth of how a guest reacts to a quiet-hour offer, so measurement can be checked.

For guest g, an offer valid on day D only in the slot [a, b) (hours), discount d (or a free dish worth d% of the
basket), channel c:
- organic order that day with p_day = 1 - (1 - p0_7d)^(1/7) (p0_7d: the simulator's true 7-day no-contact return);
  its hour falls in the slot with q = habit x P(slot | own daypart) + (1 - habit) x P(slot | restaurant profile);
- fit = q / P(slot | restaurant profile): guests whose habits fit the slot react more;
- induced (would not have ordered that day): u = true_uplift(7-day, d, c) x SLOT_SCALE x fit -> an extra order;
- shifted (would have ordered that day at another hour): moves into the slot with
  s = SHIFT_MAX x (1 - e^(-d/9)) x (0.3 + 1.4 x price sensitivity) x fit/2 -> cannibalization;
- would have ordered in the slot anyway: uses the code (deadweight discount);
- 97% of messages are delivered (intention-to-treat: undelivered treated guests stay in the treated arm).
SLOT_SCALE, SHIFT_MAX are ASSUMPTIONS of the simulator (not findings); the planner uses its own, different numbers.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from .. import db
from ..data.simulator import DAYPARTS, hour_profile, true_uplift

SLOT_SCALE = 0.40
SHIFT_MAX = 0.35
REDEEM = 0.90
DELIVERED = 0.97


def has_truth(con=None) -> bool:
    try:
        n = db.scalar("SELECT count(*) FROM sim_truth_guests WHERE daypart IS NOT NULL", con=con)
        return bool(n)
    except Exception:
        return False


def slot_mass(prof: np.ndarray, a: int, b: int) -> float:
    return float(prof[a:b].sum())


def truth_frame(guest_refs: list[str], day: date, a: int, b: int, con=None) -> pd.DataFrame:
    """Per guest: true p_day, q (share of their orders in the slot), fit, price sensitivity, recency, churned."""
    sel = pd.DataFrame({"guest_ref": list(guest_refs)})
    tg = db.df("SELECT guest_ref, price_sensitivity, churned, daypart, habit FROM sim_truth_guests", con=con)
    p0 = db.df("SELECT guest_ref, p0_true FROM sim_truth_uplift WHERE channel = 'sms' AND discount_pct = 0", con=con)
    as_of = db.scalar("SELECT max(as_of) FROM sim_truth_uplift", con=con)
    last = db.df("SELECT guest_ref, max(created_at) AS last_at FROM orders GROUP BY 1", con=con)
    t = sel.merge(tg, on="guest_ref", how="left").merge(p0, on="guest_ref", how="left").merge(last, on="guest_ref",
                                                                                            how="left")
    prof = hour_profile(day)
    rest_q = slot_mass(prof, a, b)
    part_q = {}
    for k, (pa, pb) in DAYPARTS.items():
        lo, hi = max(a, pa), min(b, pb)
        inside = prof[lo:hi].sum() if hi > lo else 0.0
        part_q[k] = float(inside / max(prof[pa:pb].sum(), 1e-9))
    t["price_sensitivity"] = t.price_sensitivity.fillna(0.45)
    t["habit"] = t.habit.fillna(0.0)
    t["churned"] = t.churned.fillna(False).astype(bool)
    t["p0_true"] = t.p0_true.fillna(0.01).clip(0, 0.97)
    t["p_day"] = 1 - (1 - t.p0_true) ** (1 / 7)
    t["q"] = t.habit * t.daypart.map(part_q).fillna(rest_q) + (1 - t.habit) * rest_q
    t["fit"] = (t.q / max(rest_q, 1e-9)).clip(0.05, 4.0)
    ref = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp(day)
    days_ahead = max(0, (pd.Timestamp(day) - ref).days)
    t["recency"] = ((ref - pd.to_datetime(t.last_at).dt.normalize()).dt.days + days_ahead).fillna(365).astype(float)
    return t


def response(t: pd.DataFrame, d_equiv: np.ndarray, channel: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """True induced (u) and shift (s) probabilities for each guest's own offer."""
    u = np.zeros(len(t))
    for ch in set(channel.tolist()):
        for d in set(np.asarray(d_equiv).tolist()):
            m = (channel == ch) & (d_equiv == d)
            if m.any():
                u[m] = true_uplift(t.recency.to_numpy()[m], t.price_sensitivity.to_numpy()[m],
                                   t.churned.to_numpy()[m], float(d), ch)
    u = np.clip(u * SLOT_SCALE * t.fit.to_numpy(), 0, 0.6)
    s = SHIFT_MAX * (1 - np.exp(-np.asarray(d_equiv, float) / 9.0)) * (0.3 + 1.4 * t.price_sensitivity.to_numpy()) \
        * np.clip(t.fit.to_numpy(), 0.0, 2.0) / 2.0
    return u, np.clip(s, 0, 0.9)


def expected_effect(t: pd.DataFrame, d_equiv, channel) -> dict:
    """True expected extra orders per treated guest (day and slot), the quantity measurement must recover."""
    u, s = response(t, np.asarray(d_equiv), np.asarray(channel))
    p, q = t.p_day.to_numpy(), t.q.to_numpy()
    day = DELIVERED * (1 - p) * u
    slot = DELIVERED * ((1 - p) * u + p * (1 - q) * s)
    return {"day": day, "slot": slot, "cannibalized": DELIVERED * p * (1 - q) * s}


def draw(t: pd.DataFrame, treated: np.ndarray, d_equiv, channel, seed: int) -> pd.DataFrame:
    """One simulated day: did each guest order, inside the slot or not, and did they use the code."""
    rng = np.random.default_rng(seed)
    n = len(t)
    p, q = t.p_day.to_numpy(), t.q.to_numpy()
    u, s = response(t, np.asarray(d_equiv), np.asarray(channel))
    organic = rng.random(n) < p
    in_slot = organic & (rng.random(n) < q)
    got = treated & (rng.random(n) < DELIVERED)
    shifted = got & organic & ~in_slot & (rng.random(n) < s)
    induced = got & ~organic & (rng.random(n) < u)
    day_orders = (organic | induced).astype(int)
    slot_orders = (in_slot | shifted | induced).astype(int)
    used = got & (shifted | induced | (in_slot & (rng.random(n) < REDEEM)))
    return pd.DataFrame({"guest_ref": t.guest_ref.to_numpy(), "day_orders": day_orders, "slot_orders": slot_orders,
                         "used_code": used, "induced": induced, "shifted": shifted, "delivered": got})
