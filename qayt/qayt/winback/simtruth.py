"""Simulator only: the hidden truth of why each lapsed guest left, and how they react to a coupon.

This is what makes the funnel provable. Every lapsed simulated guest gets a hidden true reason:
- price-sensitive guests (reason "price") respond strongly to a coupon;
- guests who left over food quality, wrong items, delivery, courier, moving or health barely react;
- the interview answers in the call service come from this same hidden reason (passed in `simulate`,
  honored only in dry-run), so the report can be checked against the truth.

The reason mix is an ASSUMPTION of the simulator, not a finding. Two mixes:
- "segment" (default): event-driven reasons (bad order, moving) are more common after an abrupt stop and
  price/competition after a slow fade; a late or cancelled last order raises "late_delivery"; the guest's
  hidden price sensitivity raises "price".
- "neutral": the same mix for both segments, to show that the per-segment measurement does not just echo the
  assumption (`--truth neutral`).
"""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from .. import db
from .reasons import REASONS

MIX = {
    "abrupt": {"food_quality": .17, "wrong_or_missing_items": .11, "late_delivery": .17, "courier_behaviour": .07,
               "price": .12, "moved_or_away": .11, "switched_competitor": .10, "ordering_problem": .06,
               "health_diet": .03, "other": .06},
    "fading": {"food_quality": .08, "wrong_or_missing_items": .03, "late_delivery": .06, "courier_behaviour": .02,
               "price": .33, "moved_or_away": .07, "switched_competitor": .22, "ordering_problem": .06,
               "health_diet": .07, "other": .06},
}
MIX["neutral"] = {r: (MIX["abrupt"][r] + MIX["fading"][r]) / 2 for r in REASONS}

# How much of the coupon effect reaches a guest who left for this reason (1.0 = fully price-driven).
COUPON_RESPONSE = {"price": 1.0, "switched_competitor": 0.40, "ordering_problem": 0.25, "other": 0.25,
                   "food_quality": 0.07, "wrong_or_missing_items": 0.10, "late_delivery": 0.10,
                   "courier_behaviour": 0.08, "health_diet": 0.05, "moved_or_away": 0.0}
CALLBACK_P = {"food_quality": .6, "wrong_or_missing_items": .65, "late_delivery": .55, "courier_behaviour": .6,
              "price": .2, "moved_or_away": .05, "switched_competitor": .2, "ordering_problem": .5,
              "health_diet": .1, "other": .3}
MAX_COUPON_LIFT = 0.48     # at a large discount, for a fully price-driven guest
MESSAGE_LIFT = 0.02        # "we miss you" alone, any reason except moved
REDEEM_P = 0.92            # a returning treated guest uses the code
CALL_LIFT = {True: 0.06, False: 0.015}   # being heard on a call (wants a manager callback -> bigger)


def _u(key: str) -> float:
    """Deterministic uniform(0, 1) from a string."""
    return int(hashlib.sha256(key.encode()).hexdigest()[:13], 16) / 16 ** 13


def has_truth(con=None) -> bool:
    try:
        return (db.scalar("SELECT count(*) FROM sim_truth_guests", con=con) or 0) > 0
    except Exception:
        return False


def assign(lapsed: pd.DataFrame, seed: int = 7, mix: str = "segment", con=None) -> pd.DataFrame:
    """Hidden reason + details per lapsed guest (deterministic per guest_ref and seed)."""
    ps = db.df("SELECT guest_ref, price_sensitivity FROM sim_truth_guests", con=con)
    p0 = db.df("""SELECT guest_ref, p0_true FROM sim_truth_uplift WHERE channel = 'sms' AND discount_pct = 0""", con=con)
    t = lapsed[["guest_ref", "lapse_type", "last_order_bad", "fav_dish", "home_branch", "last_order_at"]].merge(
        ps, on="guest_ref", how="left").merge(p0, on="guest_ref", how="left")
    t["price_sensitivity"] = t.price_sensitivity.fillna(0.45)
    t["p0_true"] = t.p0_true.fillna(0.02).clip(0, 0.5)
    reasons = []
    for r in t.itertuples():
        base = MIX["neutral" if mix == "neutral" else r.lapse_type]
        w = np.array([base[x] for x in REASONS], dtype=float)
        w[REASONS.index("price")] *= 0.4 + 1.6 * r.price_sensitivity
        if r.last_order_bad:
            w[REASONS.index("late_delivery")] *= 3.0
        w /= w.sum()
        u = _u(f"reason:{seed}:{r.guest_ref}")
        reasons.append(REASONS[int(np.searchsorted(np.cumsum(w), u, side="right").clip(0, len(REASONS) - 1))])
    t["true_reason"] = reasons
    t["wants_callback"] = [_u(f"cb:{seed}:{g}") < CALLBACK_P[x] for g, x in zip(t.guest_ref, t.true_reason)]
    t["approx_date"] = pd.to_datetime(t.last_order_at).dt.strftime("%Y-%m-%d")
    return t[["guest_ref", "true_reason", "wants_callback", "fav_dish", "home_branch", "approx_date",
              "price_sensitivity", "p0_true"]]


def p_return_sms(reason: str, discount_pct: int, price_sens: float, p0: float, treated: bool) -> float:
    """True P(order within the return window) after the SMS (treated) or nothing (control)."""
    if not treated:
        return p0
    coupon = MAX_COUPON_LIFT * (1 - np.exp(-discount_pct / 10.0)) * (0.55 + 0.9 * price_sens)
    lift = COUPON_RESPONSE.get(reason, 0.2) * coupon + (0 if reason == "moved_or_away" else MESSAGE_LIFT)
    return float(min(0.95, p0 + (1 - p0) * lift))


def returned_sms(guest_ref: str, seed: int, p: float) -> tuple[bool, bool, int]:
    """(returned, redeemed the code, day of return 1..7) — deterministic draws."""
    ret = _u(f"ret1:{seed}:{guest_ref}") < p
    red = ret and _u(f"red:{seed}:{guest_ref}") < REDEEM_P
    day = 1 + int(_u(f"day:{seed}:{guest_ref}") * 7)
    return ret, red, day


def returned_after_call(guest_ref: str, seed: int, p0: float, called_answered: bool, wants_callback: bool) -> bool:
    p = p0 + (CALL_LIFT[bool(wants_callback)] if called_answered else 0.0)
    return _u(f"ret2:{seed}:{guest_ref}") < p


# ---------------------------------------------------------------- "we fixed it" (closed loop), simulator only
# ASSUMPTIONS of the simulator, not findings:
# - the guests in this test already ignored one coupon (they were interviewed because they did not come back), so a
#   second offer works at REPEAT_OFFER_DAMP of the first one's lift;
# - telling a guest that the problem THEY named was fixed adds a modest extra return on top of the same offer, only
#   when the fix addresses their true reason (prior: Uber's field test, where an apology plus a coupon paid for itself
#   and an apology alone did not, NBER w25676). Moving away or health: none.
REPEAT_OFFER_DAMP = 0.4
FIX_TELL_LIFT = {"food_quality": 0.10, "wrong_or_missing_items": 0.10, "late_delivery": 0.12,
                 "courier_behaviour": 0.08, "ordering_problem": 0.10, "price": 0.03, "switched_competitor": 0.03,
                 "other": 0.03, "moved_or_away": 0.0, "health_diet": 0.0}
FIX_WINDOW_WEEKS = 2   # 14-day return window


def p_return_fix(true_reason: str, problem: str, arm: str, discount_pct: int, price_sens: float, p0: float) -> float:
    """True P(order within 14 days) after the fix message. arm: A = "we fixed it" + offer, B = offer only, C = none."""
    base = 1 - (1 - p0) ** FIX_WINDOW_WEEKS
    if arm == "C":
        return float(base)
    first = p_return_sms(true_reason, discount_pct, price_sens, p0, True)
    lift = (first - p0) / (1 - p0) if p0 < 1 else 0.0
    p = base + (1 - base) * REPEAT_OFFER_DAMP * lift
    if arm == "A" and true_reason == problem:
        p += (1 - p) * FIX_TELL_LIFT.get(true_reason, 0.0)
    return float(min(0.95, p))


def returned_after_fix(fix_id: str, guest_ref: str, p: float) -> bool:
    return _u(f"fix:{fix_id}:{guest_ref}") < p
