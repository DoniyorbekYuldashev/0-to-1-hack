"""Budget planner: who to contact, with which offer and channel, for maximum expected profit.

Per guest and action (discount d, channel c):
    p0      = P(return in 7 days | no contact)                 (uplift model m0)
    u       = uplift of this action                            (m1 - m0)
    profit  = u * AOV * (margin - d)      incremental orders earn the discounted margin
              - p0 * AOV * d              guests who would come anyway still use the discount
              - channel_cost
    spend   = (p0 + u) * AOV * d + channel_cost     expected cash cost of the campaign

Rules: discount never pushes the guest's usual basket below the owner's margin floor; SMS/call only with
consent and 09:00-18:00 Tashkent; max 1 promo per guest per 7 days; a random control group is held out
to measure the real effect. Selection: greedy by profit per so'm until the budget (or N returns) is reached.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..config import CAMPAIGN_WINDOW_DAYS, CHANNELS, DISCOUNT_LEVELS, OUTREACH_CHANNELS, VAR_DIR, ChannelPrices, Guardrails
from ..outreach.messages import guest_message
from . import models
from .channels import availability
from .guests import favorite_items, guest_features, guest_profile, last_contacts, segment

QUIET_SLOT_FACTOR = 0.9   # assumption: an offer valid only in quiet hours converts 10% less
MIN_UPLIFT = 0.01         # do not message guests the offer barely moves (message fatigue)
LTV_SHARE = 0.35          # Growth view: share of a reactivated guest's next-90-day margin counted


GOALS = {
    "sleeping": "guests who ordered 21-120 days ago",
    "vip_at_risk": "top-10% spenders (180 days) who are late vs their usual rhythm",
    "second_order": "guests with exactly one order, 7-45 days ago",
    "lost": "guests silent for 120-240 days",
    "all": "everyone silent for 7+ days",
    "service_recovery": "guests whose last order (3-45 days ago) was late (60+ min) or cancelled, not back since",
}
LATE_MINUTES = 60


@dataclass
class PlanRequest:
    goal: str = "sleeping"
    budget_uzs: int | None = None
    bring_back_n: int | None = None
    send_at: datetime | None = None
    control_share: float | None = None
    channels: tuple = OUTREACH_CHANNELS
    discounts: tuple = DISCOUNT_LEVELS
    max_discount_pct: int | None = None
    margin_floor_pct: float | None = None
    include_ltv: bool = False
    restrict_to_quiet: bool = True
    exclude_recent_contact_days: int = 7
    seed: int = 42
    label: str = ""


def _goal_mask(f: pd.DataFrame, goal: str) -> pd.Series:
    if goal == "sleeping":
        return (f.recency_days > 21) & (f.recency_days <= 120)
    if goal == "vip_at_risk":
        return segment(f) == "vip_at_risk"
    if goal == "second_order":
        return (f.n_orders == 1) & (f.recency_days >= 7) & (f.recency_days <= 45)
    if goal == "lost":
        return (f.recency_days > 120) & (f.recency_days <= 240)
    if goal == "all":
        return f.recency_days >= 7
    if goal == "service_recovery":
        bad = f["last_order_bad"] if "last_order_bad" in f else pd.Series(False, index=f.index)
        return bad.fillna(False).astype(bool) & (f.recency_days >= 3) & (f.recency_days <= 45)
    raise ValueError(f"unknown goal {goal}; one of {list(GOALS)}")


def _restaurant(con=None) -> dict:
    r = db.df("SELECT * FROM restaurants LIMIT 1", con=con)
    return r.iloc[0].to_dict() if len(r) else {"restaurant_id": "unknown", "name": "Restaurant",
                                               "margin_floor_pct": 0.3, "courier_cost_uzs": 0}


def _quiet_window(branch_slots: dict, branch_id: str, send_at: datetime) -> tuple[str, str]:
    """Best quiet slot of the guest's home branch that starts after the send time."""
    slots = branch_slots.get(branch_id) or []
    later = [s for s in slots if int(s["from"][:2]) > send_at.hour]
    s = (later or slots or [None])[0]
    return (s["from"], s["to"]) if s else ("15:00", "18:00")


def stop_list_today(day, con=None) -> dict[str, set]:
    sl = db.df("SELECT branch_id, item_id FROM stop_list WHERE day = ?", [pd.Timestamp(day).date()], con=con)
    out: dict[str, set] = {}
    for r in sl.itertuples():
        out.setdefault(r.branch_id, set()).add(r.item_id)
    return out


def score_guests(as_of: datetime, con=None) -> pd.DataFrame:
    """Features + profile + p0 for every guest (the 'scoring' step, no LLM)."""
    f = guest_features(as_of, con=con)
    prof = guest_profile(con=con)
    f = f.merge(prof, on="guest_ref", how="left")
    um = models.uplift_model()
    f["p0"] = um.p0(f) if um is not None else np.nan
    f["segment"] = segment(f)
    last = db.df(
        f"""SELECT guest_ref, arg_max(CASE WHEN cancel_reason IS NOT NULL OR coalesce(delivery_minutes, 0) >= {LATE_MINUTES}
                                      THEN 1 ELSE 0 END, created_at) = 1 AS last_order_bad
            FROM orders WHERE created_at < ? GROUP BY guest_ref""", [as_of], con=con)
    f = f.merge(last, on="guest_ref", how="left")
    f["last_order_bad"] = f["last_order_bad"].fillna(False).astype(bool)
    return f


def plan(req: PlanRequest, con=None, quiet_slots: list[dict] | None = None) -> dict:
    g = Guardrails()
    rest = _restaurant(con)
    floor = req.margin_floor_pct if req.margin_floor_pct is not None else float(rest.get("margin_floor_pct") or g.margin_floor_pct)
    max_disc = min(req.max_discount_pct or g.max_discount_pct, g.max_discount_pct)
    control_share = g.control_share if req.control_share is None else req.control_share
    as_of = models.today(con)
    send_at = req.send_at or (as_of + timedelta(hours=11))
    prices = ChannelPrices()
    um = models.uplift_model()
    if um is None:
        return {"error": "no uplift model yet: run one randomized test campaign first (Refill explores with priors)"}

    f = score_guests(as_of, con=con)
    excluded: dict[str, int] = {}
    cand = f[_goal_mask(f, req.goal)].copy()
    n_candidates = len(cand)

    lc = last_contacts(send_at, days=req.exclude_recent_contact_days, con=con)
    if len(lc):
        capped = cand.guest_ref.isin(lc.guest_ref)
        excluded["frequency_cap"] = int(capped.sum())
        cand = cand[~capped]
    lc30 = last_contacts(send_at, days=30, con=con)
    fatigue = dict(zip(lc30.guest_ref, lc30.n_contacts)) if len(lc30) else {}
    cand["contacts_30d"] = cand.guest_ref.map(fatigue).fillna(0).astype(int)

    avail = availability(cand, send_at, g)
    allowed_channels = [c for c in req.channels if c in um.channels_seen]
    avail = avail[allowed_channels]
    no_ch = ~avail.any(axis=1)
    excluded["no_allowed_channel"] = int(no_ch.sum())
    cand, avail = cand[~no_ch].reset_index(drop=True), avail[~no_ch].reset_index(drop=True)
    if cand.empty:
        return {"error": "no guests match", "excluded": excluded}

    global_aov = float(f.aov.median())
    aov = (cand.aov * cand.n_orders + global_aov * 2) / (cand.n_orders + 2)  # shrink small histories
    margin = cand.basket_margin.clip(0.05, 0.9).to_numpy()
    p0 = cand.p0.to_numpy()
    ltv_value = (LTV_SHARE * margin * aov * np.clip(cand.n_180.to_numpy() / 2, 1, 6)).to_numpy()
    discounts = [d for d in req.discounts if d <= max_disc]

    best = {"profit": np.full(len(cand), -np.inf), "u": np.zeros(len(cand)), "spend": np.zeros(len(cand)),
            "disc": np.zeros(len(cand), dtype=int), "chan": np.array([None] * len(cand), dtype=object),
            "obj": np.full(len(cand), -np.inf)}
    floor_limited = np.zeros(len(cand), dtype=bool)
    best_unconstrained = np.zeros(len(cand), dtype=int)
    best_unc_obj = np.full(len(cand), -np.inf)
    for c in allowed_channels:
        ok_c = avail[c].to_numpy()
        ccost = prices.cost(c)
        for d in discounts:
            u = um.uplift(cand, d, c, p0=p0)
            if req.restrict_to_quiet:
                u = u * QUIET_SLOT_FACTOR
            dd = d / 100.0
            profit = u * aov * (margin - dd) - p0 * aov * dd - ccost
            spend = (p0 + u) * aov * dd + ccost
            obj = profit + (u * ltv_value if req.include_ltv else 0)
            obj = np.where((u >= MIN_UPLIFT) & ok_c, obj, -np.inf)
            # what would be best without the floor (to report how often the floor binds)
            better_unc = obj > best_unc_obj
            best_unc_obj = np.where(better_unc, obj, best_unc_obj)
            best_unconstrained = np.where(better_unc, d, best_unconstrained)
            floor_ok = (margin - dd) >= floor
            obj = np.where(floor_ok, obj, -np.inf)
            better = obj > best["obj"]
            for k, v in (("obj", obj), ("profit", profit), ("u", u), ("spend", spend)):
                best[k] = np.where(better, v, best[k])
            best["disc"] = np.where(better, d, best["disc"])
            best["chan"] = np.where(better, c, best["chan"])
    floor_limited = (best_unconstrained > best["disc"]) & np.isfinite(best["obj"])

    cand = cand.assign(action_discount=best["disc"], action_channel=best["chan"], uplift=best["u"],
                       exp_profit=best["profit"], exp_spend=best["spend"], objective=best["obj"],
                       aov_est=aov.to_numpy(), margin_est=margin, floor_limited=floor_limited)
    viable = cand[np.isfinite(cand.objective)].copy()
    excluded["no_effective_offer"] = int(len(cand) - len(viable))
    viable["ratio"] = viable.objective / (viable.exp_spend + 500.0)
    viable = viable.sort_values("ratio", ascending=False).reset_index(drop=True)

    # learning curve over all viable guests (profit-ordered), for the sweet spot
    cum_spend = viable.exp_spend.cumsum().to_numpy()
    cum_profit = viable.exp_profit.cumsum().to_numpy()
    cum_ret = viable.uplift.cumsum().to_numpy()
    curve = []
    if len(viable):
        idx = np.unique(np.linspace(0, len(viable) - 1, 40).astype(int))
        curve = [{"guests": int(i + 1), "spend": int(cum_spend[i]), "profit": int(cum_profit[i]),
                  "returns": round(float(cum_ret[i]), 1)} for i in idx]
        k = int(np.argmax(cum_profit))
        sweet = {"guests": k + 1, "spend": int(cum_spend[k]), "profit": int(cum_profit[k]),
                 "returns": round(float(cum_ret[k]), 1)}
    else:
        sweet = {"guests": 0, "spend": 0, "profit": 0, "returns": 0}

    # selection (treated share scales spend: control guests cost nothing)
    treat_share = 1 - control_share
    positive = viable[viable.objective > 0]
    if req.bring_back_n:
        need = req.bring_back_n / treat_share
        n_take = int(np.searchsorted(cum_ret, need) + 1)
        sel = viable.iloc[:min(n_take, len(viable))]
        mode = "bring_back_n"
    elif req.budget_uzs:
        n_take = int(np.searchsorted(cum_spend * treat_share, req.budget_uzs, side="right"))
        sel = positive.iloc[:min(n_take, len(positive))]
        mode = "budget"
    else:
        cap = g.daily_budget_cap_uzs
        n_take = int(np.searchsorted(positive.exp_spend.cumsum().to_numpy() * treat_share, cap, side="right"))
        sel = positive.iloc[:n_take]
        mode = "max_profit"
    sel = sel.copy()

    # random control holdout (deterministic per plan seed)
    rng = np.random.default_rng(req.seed)
    is_ctrl = rng.random(len(sel)) < control_share
    # the random draw can leave more treated guests than expected: never exceed the budget or the daily cap
    limit = min(req.budget_uzs or g.daily_budget_cap_uzs, g.daily_budget_cap_uzs)
    keep = np.cumsum(np.where(is_ctrl, 0.0, sel.exp_spend.to_numpy())) <= limit
    sel, is_ctrl = sel[keep].copy(), is_ctrl[keep]
    sel["variant"] = np.where(is_ctrl, "control", [f"{c}_{d}" for c, d in zip(sel.action_channel, sel.action_discount)])
    trt = sel[~is_ctrl]

    # offers: dish (favorite, not on stop-list), validity in the home branch's quiet slot, promo code, text
    plan_id = "p_" + uuid.uuid4().hex[:10]
    stop = stop_list_today(as_of, con=con)
    fav = favorite_items(con=con).set_index("guest_ref")["fav_items"].to_dict()
    names = db.df("SELECT item_id, name FROM menu_items", con=con).set_index("item_id")["name"].to_dict()
    slots_by_branch: dict[str, list] = {}
    for s in (quiet_slots or []):
        if s["day"] == str(as_of.date()):
            slots_by_branch.setdefault(s["branch_id"], []).append(s)
    for b in slots_by_branch:
        slots_by_branch[b].sort(key=lambda s: -s["spare_orders"])
    until = (as_of + timedelta(days=CAMPAIGN_WINDOW_DAYS - 1)).strftime("%d.%m")
    brand = str(rest.get("name", "")).replace(" (demo)", "")
    rows = []
    for r in sel.itertuples():
        fv = fav.get(r.guest_ref)
        items = [i for i in (list(fv) if fv is not None else []) if i not in stop.get(r.home_branch_id, set())]
        dish_id = items[0] if items else "m_plov"
        h_from, h_to = _quiet_window(slots_by_branch, r.home_branch_id, send_at) if req.restrict_to_quiet else ("10:00", "23:00")
        code = None if r.variant == "control" else _code(plan_id, r.guest_ref)
        d = int(r.action_discount)
        msg = guest_message(r.action_channel, r.language or "uz_latn", d, apology=req.goal == "service_recovery",
                            dish=names.get(dish_id, dish_id),
                            code=code or "", h_from=h_from, h_to=h_to, until=until, brand=brand)
        valid_from = datetime.combine(as_of.date(), datetime.min.time()) + timedelta(hours=int(h_from[:2]))
        valid_to = valid_from.replace(hour=0) + timedelta(days=CAMPAIGN_WINDOW_DAYS - 1, hours=int(h_to[:2]) or 24)
        rows.append({
            "guest_ref": r.guest_ref, "variant": r.variant, "channel": r.action_channel, "discount_pct": d,
            "promo_code": code, "dish_id": dish_id, "dish": names.get(dish_id, dish_id), "language": r.language,
            "home_branch_id": r.home_branch_id, "message": msg if r.variant != "control" else None,
            "valid_from": valid_from.isoformat(), "valid_to": valid_to.isoformat(),
            "p0": round(float(r.p0), 4), "uplift": round(float(r.uplift), 4), "exp_profit": int(r.exp_profit),
            "exp_spend": int(r.exp_spend), "recency_days": round(float(r.recency_days), 1),
            "segment": r.segment, "floor_limited": bool(r.floor_limited), "contacts_30d": int(r.contacts_30d),
            "consent_sms": bool(r.consent_sms), "consent_call": bool(r.consent_call),
        })
    assign = pd.DataFrame(rows)

    t = assign[assign.variant != "control"] if len(assign) else assign
    exp = {
        "returns": round(float(t.uplift.sum()), 1) if len(t) else 0.0,
        "returns_anyway": round(float(t.p0.sum()), 1) if len(t) else 0.0,
        "spend_uzs": int(t.exp_spend.sum()) if len(t) else 0,
        "discount_cost_uzs": int((t.exp_spend - t.channel.map(prices.cost)).sum()) if len(t) else 0,
        "channel_cost_uzs": int(t.channel.map(prices.cost).sum()) if len(t) else 0,
        "profit_uzs": int(t.exp_profit.sum()) if len(t) else 0,
    }
    exp["revenue_uzs"] = int((trt.uplift * trt.aov_est).sum()) if len(trt) else 0
    exp["roi"] = round(exp["profit_uzs"] / exp["spend_uzs"], 2) if exp["spend_uzs"] else None
    exp["cost_per_return_uzs"] = int(exp["spend_uzs"] / exp["returns"]) if exp["returns"] else None

    by_channel = {c: {"guests": int((t.channel == c).sum()), "cost_uzs": int((t.channel == c).sum() * prices.cost(c))}
                  for c in CHANNELS if len(t) and (t.channel == c).any()}
    by_discount = {int(d): int((t.discount_pct == d).sum()) for d in sorted(t.discount_pct.unique())} if len(t) else {}

    result = {
        "plan_id": plan_id, "created_at": datetime.now().isoformat(timespec="seconds"),
        "as_of": str(as_of.date()), "send_at": send_at.isoformat(), "goal": req.goal,
        "goal_text": GOALS.get(req.goal, req.goal), "mode": mode, "budget_uzs": req.budget_uzs,
        "bring_back_n": req.bring_back_n, "include_ltv": req.include_ltv,
        "candidates": n_candidates, "excluded": excluded,
        "selected": int(len(assign)), "contacted": int(len(t)), "control": int(len(assign) - len(t)),
        "expected": exp, "by_channel": by_channel, "by_discount": by_discount,
        "floor_limited_guests": int(t.floor_limited.sum()) if len(t) else 0,
        "fatigued_guests": int((t.contacts_30d >= 2).sum()) if len(t) else 0,
        "margin_floor_pct": floor, "max_discount_pct": max_disc, "control_share": control_share,
        "sweet_spot": sweet, "curve": curve,
        "shortfall": (req.bring_back_n is not None and exp["returns"] < req.bring_back_n * 0.98),
        "quiet_windows": {b: f"{v[0]['from']}-{v[0]['to']}" for b, v in slots_by_branch.items()},
        "assumptions": [
            ("uplift: PRIOR borrowed from the simulator (no randomized test on this data yet); the control group of"
             " this campaign will calibrate it" if getattr(um, "prior", False) else
             f"uplift from the {um.kind.upper()}-learner trained on past campaigns with random control groups"),
            f"offers valid only in quiet hours convert {int((1 - QUIET_SLOT_FACTOR) * 100)}% less (assumption)",
            "guests who would order anyway also use the code (cannibalization counted)",
            f"channel prices: SMS {prices.sms} so'm, push/Telegram ~0 (no AI calls)",
        ],
        "_assignments": assign,
    }
    save_plan(result)
    return result


def _code(plan_id: str, guest_ref: str) -> str:
    h = hashlib.sha1(f"{plan_id}:{guest_ref}".encode()).hexdigest().upper()
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    n = int(h[:12], 16)
    s = ""
    for _ in range(6):
        s += alphabet[n % 32]
        n //= 32
    return f"QYT-{s}"


PLANS_DIR = VAR_DIR / "plans"


def save_plan(p: dict) -> None:
    PLANS_DIR.mkdir(parents=True, exist_ok=True)
    summary = {k: v for k, v in p.items() if k != "_assignments"}
    (PLANS_DIR / f"{p['plan_id']}.json").write_text(json.dumps(summary, ensure_ascii=False, default=str), encoding="utf-8")
    p["_assignments"].to_parquet(PLANS_DIR / f"{p['plan_id']}.parquet", index=False)


def load_plan(plan_id: str) -> dict:
    summary = json.loads((PLANS_DIR / f"{plan_id}.json").read_text(encoding="utf-8"))
    summary["_assignments"] = pd.read_parquet(PLANS_DIR / f"{plan_id}.parquet")
    return summary


def public(p: dict, sample: int = 5) -> dict:
    """JSON-safe plan summary for tools / LLM (no full guest list)."""
    out = {k: v for k, v in p.items() if k != "_assignments"}
    a = p.get("_assignments")
    if isinstance(a, pd.DataFrame) and len(a):
        cols = ["guest_ref", "variant", "channel", "discount_pct", "dish", "p0", "uplift", "exp_profit", "message"]
        out["sample_guests"] = a[a.variant != "control"].head(sample)[cols].to_dict("records")
    return out
