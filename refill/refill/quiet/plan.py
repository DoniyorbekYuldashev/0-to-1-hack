"""Plan a quiet-hours campaign for one day, per branch (no LLM, nothing is sent here).

1. Slot: the forecast vs kitchen capacity gives quiet hours (< 50% load, from 10:00); the best window of 2-3 hours per
   branch by headroom = sum over its hours of (85% x capacity - forecast). Offers are sent 09:00-18:00 Tashkent
   (3 h before the slot, latest 17:30) and are valid only inside the slot, which may be later in the evening.
2. Guests: home branch = that branch, ordered within 240 days, not in the 5% global control, under the weekly
   frequency cap, reachable by the channel cascade push -> Telegram -> SMS (SMS only if no app/bot reach, with
   consent, inside 09:00-18:00, and no SMS from Refill this week).
3. Per guest (uplift model + order history):
   p_day   = 1 - (1 - p0_7d)^(1/7)                   would order that day anyway
   q       = share of their past orders inside the slot hours, shrunk toward the restaurant's share (K = 4)
   fit     = q / restaurant share                     habits that fit the slot react more
   sens    = model uplift at 15% - uplift at 0% (7 days, their channel): high >= 4 pp, medium >= 2 pp, else none
   u(d)    = (1 - p_day) x model uplift(d) x 0.45 x fit      induced orders (a same-day slot offer ~45% of a week's)
   s(d)    = p_day x (1 - q) x 0.30 x (1 - e^(-d/9)) x (0.3 + sens) x fit/2   moved from other hours (cannibalized)
   margin  = u x (AOV x m - cost) - (s + p_day x q x 0.9) x cost - channel cost
   where cost per order = d% x AOV for a discount, or the food cost of a free dish (a guest values it at about half
   its menu price: d = 50% x price / AOV, at most 15%).
   The depth with the best margin that keeps (AOV x m - cost) / AOV >= the owner's margin floor; no offer when the
   guest is not discount-sensitive or would order anyway (margin <= 0): that is the margin saved.
4. Selection: greedy by margin per so'm until the budget, never past a branch's headroom (expected extra orders in
   the slot), so a branch is never pushed to capacity. The local control is a random part of the same guests.
The 0.45 / 0.30 / 0.9 are planning ASSUMPTIONS; the control group measures the real effect.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..analytics import capacity, models
from ..analytics.guests import guest_features, guest_profile, segment
from ..analytics.planner import PLANS_DIR, _code, _restaurant, stop_list_today
from ..campaigns import controls
from ..config import TZ, ChannelPrices, Guardrails
from ..outreach.messages import render

KIND = "quiet_hours"
SLOT_SCALE_PLAN = 0.30   # planning prior, calibrated on the first simulated runs (model uplift runs ~1.5x hot)
SHIFT_PLAN = 0.30
REDEEM_PLAN = 0.90
TARGET_UTIL = 0.85
MIN_SLOT_HOURS, MAX_SLOT_HOURS = 2, 3
HABIT_K = 4.0
MAX_RECENCY_DAYS = 240
OFFER_DISCOUNTS = (10, 15, 20)
GIFT_ITEMS = ("m_somsa", "m_kompot", "m_achchiq")
SENS_HIGH, SENS_MED = 0.04, 0.02
GIFT_VALUE = 0.5      # a free dish the guest did not choose is worth ~half its menu price to them (assumption)
GIFT_MAX_EQUIV = 15
SEND_LEAD_H = 3
WHEN = {"today": {"uz_latn": "bugun", "uz_cyrl": "бугун", "ru": "сегодня"},
        "tomorrow": {"uz_latn": "ertaga", "uz_cyrl": "эртага", "ru": "завтра"}}


@dataclass
class QuietParams:
    day: str = "tomorrow"               # today | tomorrow | YYYY-MM-DD
    budget_uzs: int = 1_000_000
    branches: tuple | None = None
    control_share: float | None = None  # None: Mindbox rule (50/50 small, 90/10 large, off once proven)
    max_discount_pct: int | None = None
    seed: int = 7


def resolve_day(day: str, as_of: datetime) -> tuple[date, str]:
    if day in ("today", "bugun"):
        return as_of.date(), "today"
    if day in ("tomorrow", "ertaga"):
        return as_of.date() + timedelta(days=1), "tomorrow"
    d = date.fromisoformat(day)
    return d, "today" if d == as_of.date() else ("tomorrow" if d == as_of.date() + timedelta(days=1) else "day")


def _runs(hours: list[int]) -> list[tuple[int, int]]:
    return capacity._runs(hours)


def pick_slot(g: pd.DataFrame) -> dict | None:
    """g: one branch, one day, annotated forecast (open hours). Best quiet window of 2-3 hours by headroom."""
    g = g.sort_values("ts")
    hours = g.ts.dt.hour.to_numpy()
    mu = g.forecast.to_numpy()
    cap = g.capacity.to_numpy().astype(float)
    best = None
    for a, z in _runs(hours[g.quiet.to_numpy()].tolist()):
        for L in range(min(MAX_SLOT_HOURS, z - a), MIN_SLOT_HOURS - 1, -1):
            for s in range(a, z - L + 1):
                m = (hours >= s) & (hours < s + L)
                head = float(np.clip(TARGET_UTIL * cap[m] - mu[m], 0, None).sum())
                util = float((mu[m] / cap[m]).mean())
                if best is None or head > best["headroom"] + 1e-9:
                    best = {"from_h": int(s), "to_h": int(s + L), "headroom": head, "util": util,
                            "forecast": float(mu[m].sum()), "capacity_slot": float(cap[m].sum())}
    if best is None:
        return None
    best["share_of_day"] = best["forecast"] / max(float(mu.sum()), 1e-9)
    return best


def send_time(day: date, from_h: int) -> datetime:
    h = min(max(from_h - SEND_LEAD_H, 9), 17)
    return datetime.combine(day, datetime.min.time()).replace(hour=h, minute=30 if h == 17 else 0, tzinfo=TZ)


def hour_shares(as_of: datetime, con=None) -> pd.DataFrame:
    """Each guest's orders per hour of day over the last 365 days (G x 24)."""
    h = db.df("""SELECT guest_ref, hour(created_at) AS h, count(*) AS n FROM orders
                 WHERE created_at < ?::TIMESTAMP AND created_at >= ?::TIMESTAMP - INTERVAL 365 DAY GROUP BY 1, 2""",
              [as_of, as_of], con=con)
    return h.pivot_table(index="guest_ref", columns="h", values="n", fill_value=0).reindex(columns=range(24),
                                                                                           fill_value=0)


def tier(sens: np.ndarray) -> np.ndarray:
    return np.where(sens >= SENS_HIGH, "high", np.where(sens >= SENS_MED, "medium", "none"))


def cascade(cand: pd.DataFrame, send_at: datetime, sms_used: pd.Series, g: Guardrails) -> np.ndarray:
    """push -> telegram -> SMS (only for guests unreachable elsewhere; consent, window, weekly SMS cap)."""
    window = g.sms_call_window[0] <= send_at.hour < g.sms_call_window[1]
    push = cand.consent_push.fillna(False).astype(bool).to_numpy()
    tgm = cand.consent_telegram.fillna(False).astype(bool).to_numpy()
    sms = (cand.consent_sms.fillna(False) & ~cand.opted_out_sms.fillna(False)).astype(bool).to_numpy() & window \
        & (sms_used.to_numpy() < controls.FrequencyCap().sms_per_week)
    return np.where(push, "push", np.where(tgm, "telegram", np.where(sms, "sms", None)))


def plan(params: QuietParams | None = None, con=None, fc: pd.DataFrame | None = None) -> dict:
    P = params or QuietParams()
    g = Guardrails()
    prices = ChannelPrices()
    cap_rule = controls.FrequencyCap()
    as_of = models.today(con)
    day, when = resolve_day(P.day, as_of)
    rest = _restaurant(con)
    floor = float(rest.get("margin_floor_pct") or g.margin_floor_pct)
    max_disc = min(P.max_discount_pct or g.max_discount_pct, g.max_discount_pct)
    brand = str(rest.get("name", "")).replace(" (demo)", "")
    um = models.uplift_model()
    if um is None:
        return {"error": "no uplift model yet: run one randomized test campaign first"}
    if fc is None:
        from ..tools import core

        fc, _, _ = core._forecast_frame(max(2, (day - as_of.date()).days + 1))
    names = db.df("SELECT branch_id, name FROM branches", con=con).set_index("branch_id")["name"].to_dict()
    day_fc = fc[(fc.ts.dt.date == day) & fc.open]
    if day_fc.empty:
        return {"error": f"no forecast for {day} (forecast covers up to 7 days from {as_of.date()})"}
    run_key = f"qh-{day:%Y%m%d}-s{P.seed}" + ("-" + "-".join(sorted(P.branches)) if P.branches else "")

    # ------------------------------------------------------------------ 1. slots per branch
    slots, blocked = {}, {}
    for b, gb in day_fc.groupby("branch_id"):
        if P.branches and b not in P.branches:
            continue
        s = pick_slot(gb)
        if s is None:
            blocked[b] = "no quiet window of 2+ hours (busy all day): no offers"
            continue
        s["send_at"] = send_time(day, s["from_h"])
        slots[b] = s
    if not slots:
        return {"error": "no quiet slots", "blocked": blocked}

    # ------------------------------------------------------------------ 2. guests
    f = guest_features(as_of, con=con)
    f = f.merge(guest_profile(con), on="guest_ref", how="left")
    f = f[f.home_branch_id.isin(list(slots)) & (f.recency_days <= MAX_RECENCY_DAYS)].reset_index(drop=True)
    f["segment"] = segment(f)
    f["global_control"] = [controls.in_global_control(x) for x in f.guest_ref]
    send_ats = f.home_branch_id.map(lambda b: slots[b]["send_at"])
    first_send = min(s["send_at"] for s in slots.values())
    tot_used, sms_used = cap_rule.counts(first_send, exclude_run=run_key)
    f["contacts_7d"] = f.guest_ref.map(tot_used).fillna(0).astype(int)
    f["sms_7d"] = f.guest_ref.map(sms_used).fillna(0).astype(int)
    excluded = {"frequency_cap": int((f.contacts_7d >= cap_rule.total_per_week).sum())}
    f = f[f.contacts_7d < cap_rule.total_per_week].reset_index(drop=True)
    chans = np.array([None] * len(f), dtype=object)
    for b, s in slots.items():
        m = (f.home_branch_id == b).to_numpy()
        chans[m] = cascade(f[m], s["send_at"], f.sms_7d[m], g)
    f["channel"] = chans
    excluded["unreachable"] = int(f.channel.isna().sum())
    f = f[f.channel.notna()].reset_index(drop=True)

    # habits: share of each guest's orders inside their branch's slot, shrunk to the restaurant's share
    hs = hour_shares(as_of, con).reindex(f.guest_ref).fillna(0)
    tot = hs.sum(axis=1).to_numpy()
    in_slot = np.zeros(len(f))
    q_rest = np.zeros(len(f))
    for b, s in slots.items():
        m = (f.home_branch_id == b).to_numpy()
        in_slot[m] = hs.iloc[m, s["from_h"]:s["to_h"]].sum(axis=1).to_numpy()
        q_rest[m] = s["share_of_day"]
    q = (in_slot + HABIT_K * q_rest) / (tot + HABIT_K)
    fit = q / np.clip(q_rest, 1e-6, None)

    # ------------------------------------------------------------------ 3. offer per guest
    p0 = np.clip(um.p0(f), 0, 0.97)
    p_day = 1 - (1 - p0) ** (1 / 7)
    global_aov = float(f.aov.median())
    aov = ((f.aov * f.n_orders + global_aov * 2) / (f.n_orders + 2)).to_numpy()
    m = f.basket_margin.clip(0.05, 0.9).to_numpy()
    ch = f.channel.to_numpy()
    ch_cost = np.array([prices.cost(c) for c in ch], dtype=float)
    u15 = np.zeros(len(f))
    u0 = np.zeros(len(f))
    for c in set(ch.tolist()):
        mm = ch == c
        u15[mm] = um.uplift(f[mm], 15, c, p0=p0[mm])
        u0[mm] = um.uplift(f[mm], 0, c, p0=p0[mm])
    sens = np.clip(u15 - u0, 0, None)
    sens_norm = np.clip(sens / max(np.quantile(sens, 0.9), 1e-6), 0, 1)
    tiers = tier(sens)

    stop = {k: v for k, v in stop_list_today(day, con=con).items()}
    menu = db.df("SELECT item_id, name, category, price_uzs, cost_uzs FROM menu_items", con=con).set_index("item_id")
    actions = [{"kind": "discount", "d": d, "item": None} for d in OFFER_DISCOUNTS if d <= max_disc]
    gift_by_branch = {b: next((i for i in GIFT_ITEMS if i in menu.index and i not in stop.get(b, set())), None)
                      for b in slots}
    best = {"obj": np.full(len(f), -np.inf), "u": np.zeros(len(f)), "s": np.zeros(len(f)), "cost": np.zeros(len(f)),
            "spend": np.zeros(len(f)), "d": np.zeros(len(f)), "kind": np.array([None] * len(f), dtype=object),
            "item": np.array([None] * len(f), dtype=object)}
    for act in actions + [{"kind": "gift"}]:
        if act["kind"] == "gift":
            item = f.home_branch_id.map(gift_by_branch).to_numpy()
            ok_item = np.array([i is not None for i in item])
            price = np.array([menu.price_uzs.get(i, 0) if i else 0 for i in item], dtype=float)
            cost = np.array([menu.cost_uzs.get(i, 0) if i else 0 for i in item], dtype=float)
            d_eq = np.clip(np.round(100 * GIFT_VALUE * price / aov), 0, min(GIFT_MAX_EQUIV, max_disc))
        else:
            item = np.array([None] * len(f), dtype=object)
            ok_item = np.ones(len(f), dtype=bool)
            d_eq = np.full(len(f), float(act["d"]))
            cost = act["d"] / 100 * aov
        u7 = np.zeros(len(f))
        for c in set(ch.tolist()):
            for dv in set(d_eq[ch == c].tolist()):
                mm = (ch == c) & (d_eq == dv)
                u7[mm] = um.uplift(f[mm], dv, c, p0=p0[mm])
        u = (1 - p_day) * np.clip(u7, 0, None) * SLOT_SCALE_PLAN * fit
        s = p_day * (1 - q) * SHIFT_PLAN * (1 - np.exp(-d_eq / 9)) * (0.3 + sens_norm) * np.clip(fit, 0, 2) / 2
        dead = p_day * q * REDEEM_PLAN
        obj = u * (aov * m - cost) - (s + dead) * cost - ch_cost
        floor_ok = (aov * m - cost) / aov >= floor
        obj = np.where(floor_ok & ok_item & (d_eq > 0), obj, -np.inf)
        better = obj > best["obj"]
        for k, v in (("obj", obj), ("u", u), ("s", s), ("cost", cost), ("d", d_eq),
                     ("spend", (u + s + dead) * cost + ch_cost)):
            best[k] = np.where(better, v, best[k])
        best["kind"] = np.where(better, act["kind"], best["kind"])
        best["item"] = np.where(better, item, best["item"])

    # would order anyway at a standard 15% slot offer: deadweight discount > what the induced orders earn
    c15 = 0.15 * aov
    u15_slot = (1 - p_day) * np.clip(u15, 0, None) * SLOT_SCALE_PLAN * fit
    anyway = p_day * q * REDEEM_PLAN * c15 > u15_slot * (aov * m - c15)
    reason = np.where(tiers == "none", "not_discount_sensitive",
                      np.where(~np.isfinite(best["obj"]), "margin_floor",
                               np.where(best["obj"] <= 0, np.where(anyway, "would_order_anyway", "does_not_pay"), "offer")))
    f = f.assign(p_day=p_day, q=q, fit=fit, sens=sens, tier=tiers, aov_est=aov, margin_est=m, ch_cost=ch_cost,
                 action=best["kind"], d_equiv=best["d"], item=best["item"], cost_per_order=best["cost"],
                 exp_induced=best["u"], exp_shift=best["s"], exp_dead=p_day * q * REDEEM_PLAN,
                 exp_spend=best["spend"], exp_margin=best["obj"], reason=reason, anyway=anyway)

    # ------------------------------------------------------------------ 4. selection with controls and headroom
    # Inclusion (headroom, budget) is decided BEFORE the guest's arm and by the same rule for every arm, so treated,
    # local control and global control are the same population; only treated guests use up headroom and budget.
    viable = f[f.reason == "offer"].copy()
    viable["ratio"] = viable.exp_margin / (viable.exp_spend + 500.0)
    viable = viable.sort_values("ratio", ascending=False).reset_index(drop=True)
    ctrl = controls.local_control(KIND, int((~viable.global_control).sum()), P.control_share, exclude_run=run_key)
    head = {b: s["headroom"] for b, s in slots.items()}
    used = {b: 0.0 for b in slots}
    spend, sel_rows = 0.0, []
    budget_stop = False
    for r in viable.itertuples():
        b = r.home_branch_id
        add = r.exp_induced + r.exp_shift
        if used[b] + add > head[b]:
            continue
        if spend + r.exp_spend > P.budget_uzs:
            budget_stop = True
            break
        if r.global_control:
            arm = "global_control"
        elif controls.in_local_control(run_key, r.guest_ref, ctrl["share"]):
            arm = "control"
        else:
            arm = "treated"
            used[b] += add
            spend += r.exp_spend
        sel_rows.append((r.Index, arm))
    sel = viable.loc[[i for i, _ in sel_rows]].copy()
    sel["arm"] = [a for _, a in sel_rows]
    not_offered = f[(f.reason != "offer") & ~f.global_control]
    # margin saved: discount a blanket -15% slot offer would have given guests who order anyway
    saved = not_offered[not_offered.anyway | (not_offered.reason == "not_discount_sensitive")]
    margin_saved = float((saved.p_day * (saved.q + (1 - saved.q) * SHIFT_PLAN * 0.81) * REDEEM_PLAN * 0.15
                          * saved.aov_est).sum())

    # ------------------------------------------------------------------ offers: dish (stop-list), code, text
    fav = db.df("""WITH c AS (SELECT o.guest_ref, oi.item_id, sum(oi.qty) q FROM order_items oi JOIN orders o USING (order_id)
                              JOIN menu_items m USING (item_id) WHERE m.category = 'main' GROUP BY 1, 2)
                   SELECT guest_ref, list(item_id ORDER BY q DESC, item_id) AS items FROM c GROUP BY 1""", con=con)
    fav = dict(zip(fav.guest_ref, fav["items"]))
    popular = [i for i in menu[menu.category == "main"].index]
    rows = []
    allrows = sel.reset_index(drop=True)
    for r in allrows.itertuples():
        b = r.home_branch_id
        s = slots[b]
        out_of_stock = stop.get(b, set())
        fv = fav.get(r.guest_ref)
        items = [i for i in (list(fv) if fv is not None else []) + popular if i not in out_of_stock]
        dish_id = items[0] if items else "m_plov"
        code = _code(run_key, r.guest_ref) if r.arm == "treated" else None
        lang = r.language or "uz_latn"
        h_from, h_to = f"{s['from_h']:02d}:00", f"{s['to_h'] % 24:02d}:00"
        when_w = WHEN.get(when, WHEN["tomorrow"]).get(lang, "bugun") if when in WHEN else day.strftime("%d.%m")
        if r.action == "gift":
            gift = str(menu.name.get(r.item, r.item))
            msg = render("quiet_gift", lang, brand=brand, when=when_w, h_from=h_from, h_to=h_to, gift=gift, code=code or "")
            offer_txt = f"free {gift}"
        else:
            msg = render("quiet_offer", lang, brand=brand, when=when_w, h_from=h_from, h_to=h_to,
                         dish=str(menu.name.get(dish_id, dish_id)), d=int(r.d_equiv), code=code or "")
            offer_txt = f"-{int(r.d_equiv)}% {menu.name.get(dish_id, dish_id)}"
        rows.append({
            "guest_ref": r.guest_ref, "arm": r.arm, "branch_id": b, "branch": names.get(b, b),
            "channel": r.channel if r.arm == "treated" else None, "cascade_channel": r.channel,
            "language": lang, "segment": r.segment, "tier": r.tier, "sens_pp": round(100 * float(r.sens), 2),
            "offer_kind": r.action, "discount_pct": int(r.d_equiv), "gift_item": r.item if r.action == "gift" else None,
            "dish_id": dish_id, "offer": offer_txt, "promo_code": code, "message": msg if r.arm == "treated" else None,
            "p_day": round(float(r.p_day), 4), "q_slot": round(float(r.q), 3), "fit": round(float(r.fit), 2),
            "aov": int(r.aov_est), "margin_est": round(float(r.margin_est), 3),
            "cost_per_order": int(r.cost_per_order), "channel_cost": int(r.ch_cost) if r.arm == "treated" else 0,
            "exp_induced": round(float(r.exp_induced), 4), "exp_shift": round(float(r.exp_shift), 4),
            "exp_dead": round(float(r.exp_dead), 4), "exp_spend": int(r.exp_spend), "exp_margin": int(r.exp_margin),
            "recency_days": round(float(r.recency_days), 1), "n_orders": int(r.n_orders),
            "slot": f"{h_from}-{h_to}", "slot_from": s["from_h"], "slot_to": s["to_h"],
            "send_at": s["send_at"].isoformat(),
        })
    assign = pd.DataFrame(rows)

    # ------------------------------------------------------------------ summary per branch + before/after curve
    t_all = assign[assign.arm == "treated"] if len(assign) else assign
    branches = []
    for b, s in slots.items():
        tb = t_all[t_all.branch_id == b] if len(t_all) else t_all
        cb = assign[(assign.branch_id == b) & (assign.arm == "control")] if len(assign) else assign
        exp_slot = float((tb.exp_induced + tb.exp_shift).sum()) if len(tb) else 0.0
        exp_shift = float(tb.exp_shift.sum()) if len(tb) else 0.0
        exp_inc = float(tb.exp_induced.sum()) if len(tb) else 0.0
        gb = day_fc[day_fc.branch_id == b].sort_values("ts")
        hrs = gb.ts.dt.hour.to_numpy()
        mu = gb.forecast.to_numpy()
        capv = gb.capacity.to_numpy().astype(float)
        ins = (hrs >= s["from_h"]) & (hrs < s["to_h"])
        after = mu.copy()
        room = np.clip(TARGET_UTIL * capv - mu, 0, None) * ins
        if room.sum() > 0:
            after += exp_slot * room / room.sum()
        outside = mu * ~ins
        if outside.sum() > 0:
            after -= exp_shift * outside / outside.sum()
        util_after = float((after[ins] / capv[ins]).mean())
        branches.append({
            "branch_id": b, "branch": names.get(b, b), "slot": f"{s['from_h']:02d}:00-{s['to_h'] % 24:02d}:00",
            "send_at": s["send_at"].isoformat(), "util_before": round(s["util"], 3), "util_after": round(util_after, 3),
            "forecast_slot_orders": round(s["forecast"], 1), "headroom_orders": round(s["headroom"], 1),
            "offers": int(len(tb)), "control": int(len(cb)),
            "global_control": int(((assign.branch_id == b) & (assign.arm == "global_control")).sum()) if len(assign) else 0,
            "expected_incremental_orders": round(exp_inc, 1), "expected_slot_orders": round(exp_slot, 1),
            "expected_cannibalized": round(exp_shift, 1),
            "expected_margin_uzs": int(tb.exp_margin.sum()) if len(tb) else 0,
            "expected_spend_uzs": int(tb.exp_spend.sum()) if len(tb) else 0,
            "stop_list": [str(menu.name.get(x, x)) for x in sorted(stop.get(b, set()))],
            "curve": [{"hour": int(h), "before": round(float(x), 1), "after": round(float(y), 1), "capacity": int(c),
                       "in_slot": bool(i)} for h, x, y, c, i in zip(hrs, mu, after, capv, ins)],
        })
    branches.sort(key=lambda x: -x["expected_margin_uzs"])
    t = t_all
    exp = {"offers": int(len(t)), "incremental_orders": round(float(t.exp_induced.sum()), 1) if len(t) else 0.0,
           "slot_orders": round(float((t.exp_induced + t.exp_shift).sum()), 1) if len(t) else 0.0,
           "cannibalized_orders": round(float(t.exp_shift.sum()), 1) if len(t) else 0.0,
           "would_come_anyway_in_slot": round(float(t.exp_dead.sum()), 1) if len(t) else 0.0,
           "spend_uzs": int(t.exp_spend.sum()) if len(t) else 0,
           "margin_uzs": int(t.exp_margin.sum()) if len(t) else 0,
           "channel_cost_uzs": int(t.channel_cost.sum()) if len(t) else 0}
    cand_all = f[~f.global_control]
    by_tier = {k: int((cand_all.tier == k).sum()) for k in ("high", "medium", "none")}
    plan_id = "q_" + hashlib.sha1(f"{run_key}:{P.budget_uzs}:{P.control_share}:{P.max_discount_pct}".encode()).hexdigest()[:10]
    out = {
        "plan_id": plan_id, "kind": KIND, "run_key": run_key, "created_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "as_of": str(as_of.date()), "day": str(day), "when": when, "restaurant": brand,
        "params": asdict(P), "margin_floor_pct": floor, "max_discount_pct": max_disc, "budget_uzs": P.budget_uzs,
        "budget_binding": budget_stop,
        "branches": branches, "blocked_branches": blocked, "expected": exp,
        "candidates": int(len(cand_all)), "excluded": excluded,
        "by_tier": by_tier, "offers_by_tier": {k: int((t.tier == k).sum()) for k in ("high", "medium")} if len(t) else {},
        "by_channel": {c: int((t.channel == c).sum()) for c in ("push", "telegram", "sms") if len(t) and (t.channel == c).any()},
        "by_offer": {str(k): int(v) for k, v in t.offer_kind.value_counts().items()} if len(t) else {},
        "by_discount": {str(k): int(v) for k, v in t[t.offer_kind == "discount"].discount_pct.value_counts().sort_index().items()} if len(t) else {},
        "not_offered": {str(k): int(v) for k, v in not_offered.reason.value_counts().items()},
        "margin_saved_uzs": int(margin_saved), "would_order_anyway": int(saved.shape[0]),
        "control": {**{k: v for k, v in ctrl.items() if k != "evidence"}, "evidence": ctrl.get("evidence"),
                    "treated": int(len(t)), "local_control": int((assign.arm == "control").sum()) if len(assign) else 0,
                    "global_control": int((assign.arm == "global_control").sum()) if len(assign) else 0,
                    "global_share": controls.GLOBAL_CONTROL_SHARE},
        "frequency_cap": cap_rule.describe(),
        "sensitivity_tiers": {"high": f">= {SENS_HIGH * 100:.0f} pp", "medium": f">= {SENS_MED * 100:.0f} pp",
                              "none": f"< {SENS_MED * 100:.0f} pp", "basis": "model uplift at 15% minus at 0%, 7 days"},
        "assumptions": [
            f"a same-day offer valid only in the slot moves {SLOT_SCALE_PLAN:.0%} of a 7-day offer's uplift (planning)",
            f"guests ordering anyway at another hour move into the slot at up to {SHIFT_PLAN:.0%} x depth curve (planning)",
            f"{REDEEM_PLAN:.0%} of guests who order in the slot anyway use the code (deadweight discount)",
            f"never past {TARGET_UTIL:.0%} of kitchen capacity in a slot hour",
            "uplift: " + ("PRIOR borrowed from the simulator" if getattr(um, "prior", False)
                          else f"{um.kind.upper()}-learner trained on past randomized campaigns"),
        ],
        "_assignments": assign,
    }
    save(out)
    return out


def save(p: dict) -> None:
    PLANS_DIR.mkdir(parents=True, exist_ok=True)
    summary = {k: v for k, v in p.items() if k != "_assignments"}
    (PLANS_DIR / f"{p['plan_id']}.json").write_text(json.dumps(summary, ensure_ascii=False, default=str), encoding="utf-8")
    p["_assignments"].to_parquet(PLANS_DIR / f"{p['plan_id']}.parquet", index=False)


def load(plan_id: str) -> dict:
    summary = json.loads((PLANS_DIR / f"{plan_id}.json").read_text(encoding="utf-8"))
    summary["_assignments"] = pd.read_parquet(PLANS_DIR / f"{plan_id}.parquet")
    return summary


def public(p: dict, sample: int = 6) -> dict:
    out = {k: v for k, v in p.items() if k != "_assignments"}
    a = p.get("_assignments")
    if isinstance(a, pd.DataFrame) and len(a):
        cols = ["guest_ref", "branch", "tier", "sens_pp", "segment", "channel", "offer", "promo_code", "fit",
                "p_day", "exp_induced", "exp_margin", "message"]
        t = a[a.arm == "treated"]
        out["sample_offers"] = pd.concat([t[t.tier == "high"].head(sample - sample // 2),
                                          t[t.tier == "medium"].head(sample // 2)]).head(sample)[cols].to_dict("records")
    return out


def latest_public(sample: int = 6) -> dict | None:
    """The most recently saved quiet-hours plan, public part (for the dashboard and the site)."""
    files = sorted(PLANS_DIR.glob("q_*.json"), key=lambda f: f.stat().st_mtime, reverse=True) if PLANS_DIR.exists() else []
    for f in files:
        try:
            return public(load(f.stem), sample)
        except Exception:  # noqa: BLE001  (half-written or old format)
            continue
    return None
