"""The win-back funnel (dry-run by default), two steps:

1. find lapsed guests by their own rhythm, tag abrupt / fading;
2. SMS with a unique promo code, discount sized by the planner's profit formula under the margin floor, within the
   owner's budget (SMS cost + discounts on redemption). Measured Mindbox-style: a local control group per campaign
   (50/50 for a small segment, 90/10 for a large one, off once the effect is proven) plus the 5% global control that
   never receives any campaign. After the return window: return rate vs control per segment, incremental returns and
   margin, cost per returned guest, and the margin of campaign orders vs the owner's floor (the guardrail).

Every campaign shares the frequency cap (<= 2 promo messages and <= 1 SMS per guest per 7 days) and the send window
09:00-18:00 Tashkent.

Simulator only: returns are drawn from the hidden truth (simtruth.py), so the measured lift can be checked against the
true lift. The AI interview calls that used to follow (wave 2) were removed in the Mindbox pivot; the call service in
../outreach_call stays in the repo, unused.
"""
from __future__ import annotations

import math
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..analytics import models
from ..analytics.planner import _code, score_guests
from ..campaigns import controls, measure
from ..campaigns import store as cstore
from ..config import TZ, ChannelPrices, Guardrails
from ..outreach.messages import render
from . import simtruth
from .channels import get_channels
from .lapse import find_lapsed, segment_counts

KIND = "winback"
OFFER_DISCOUNTS = (10, 15, 20)
SEND_HOUR = 11  # simulated send time, inside 09:00-18:00
DELIVERED = {"sent", "delivered", "queued"}


@dataclass
class FunnelParams:
    budget_uzs: int = 1_000_000
    control_share: float | None = None   # None: the Mindbox rule (50/50 small, 90/10 large, off once proven)
    window_days: int = 7
    seed: int = 7
    truth_mix: str = "segment"      # simulator assumption: segment | neutral
    min_orders: int = 4
    overdue_x: float = 3.0
    min_days: int = 14
    max_days: int = 180
    dry_run: bool = True
    use_services: bool = True

    @classmethod
    def from_dict(cls, d: dict | None) -> "FunnelParams":
        """Ignores unknown keys (older clients still send call_reserve_share / holdout_share)."""
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


def _rid(campaign_id: str, guest_ref: str, wave: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"refill:{campaign_id}:{wave}:{guest_ref}"))


def size_offers(lapsed: pd.DataFrame, as_of: datetime, floor: float, max_disc: int, sms_cost: int) -> pd.DataFrame:
    """Planner formula per guest on channel SMS: profit = u*AOV*(margin-d) - p0*AOV*d - cost, margin floor kept."""
    f = score_guests(as_of)
    f = f[f.guest_ref.isin(lapsed.guest_ref)].reset_index(drop=True)
    um = models.uplift_model()
    global_aov = float(f.aov.median()) if len(f) else 50_000.0
    aov = ((f.aov * f.n_orders + global_aov * 2) / (f.n_orders + 2)).to_numpy()
    margin = f.basket_margin.clip(0.05, 0.9).to_numpy()
    p0 = f.p0.fillna(0.02).to_numpy() if um is not None else np.full(len(f), 0.02)
    best_obj = np.full(len(f), -np.inf)
    best = {"d": np.zeros(len(f), dtype=int), "u": np.zeros(len(f)), "profit": np.zeros(len(f)),
            "spend": np.zeros(len(f))}
    for d in [x for x in OFFER_DISCOUNTS if x <= max_disc]:
        u = um.uplift(f, d, "sms", p0=p0) if um is not None else np.full(len(f), 0.03)
        dd = d / 100
        profit = u * aov * (margin - dd) - p0 * aov * dd - sms_cost
        spend = (p0 + u) * aov * dd + sms_cost
        ok = (margin - dd) >= floor
        obj = np.where(ok, profit, -np.inf)
        better = obj > best_obj
        best_obj = np.where(better, obj, best_obj)
        for k, v in (("d", d), ("u", u), ("profit", profit), ("spend", spend)):
            best[k] = np.where(better, v, best[k])
    return pd.DataFrame({"guest_ref": f.guest_ref, "discount_pct": best["d"].astype(int),
                         "model_uplift": best["u"], "exp_profit": best["profit"], "exp_spend": best["spend"],
                         "aov_est": aov, "margin_est": margin, "p0_model": p0,
                         "floor_ok": np.isfinite(best_obj)})


def _rates(rows: list[dict]) -> dict:
    """Return rate treated vs local control with a 90% interval (the per-segment view managers read)."""
    t = [x for x in rows if x["arm"] == "treated"]
    c = [x for x in rows if x["arm"] == "control"]
    n_t, n_c = len(t), len(c)
    r_t, r_c = sum(x["returned"] for x in t), sum(x["returned"] for x in c)
    pt = r_t / n_t if n_t else 0.0
    pc = r_c / n_c if n_c else None
    out = {"treated": n_t, "treated_returned": r_t, "treated_rate": round(pt, 4), "control": n_c,
           "control_returned": r_c, "control_rate": None if pc is None else round(pc, 4)}
    if n_t and n_c:
        se = math.sqrt(pt * (1 - pt) / n_t + pc * (1 - pc) / n_c)
        lift = pt - pc
        out |= {"lift_pp": round(100 * lift, 1),
                "ci90_pp": [round(100 * (lift - 1.645 * se), 1), round(100 * (lift + 1.645 * se), 1)],
                "significant": bool(abs(lift) > 1.645 * se), "_se": se, "_lift": lift}
    else:
        out |= {"lift_pp": None, "ci90_pp": None, "significant": None}
    cost = sum(x.get("sms_cost", 0) + x.get("discount_cost", 0) for x in t)
    extra = out.get("_lift", 0.0) * n_t
    out |= {"cost_uzs": cost, "cost_per_returned_uzs": int(cost / r_t) if r_t else None,
            "extra_returned": round(extra, 1) if n_c else None,
            "cost_per_extra_returned_uzs": int(cost / extra) if n_c and extra > 0.5 else None}
    return out


def run(params: FunnelParams | None = None, *, channels: dict | None = None, log=print) -> dict:
    P = params or FunnelParams()
    g = Guardrails()
    prices = ChannelPrices()
    as_of = models.today()
    rest = db.df("SELECT * FROM restaurants LIMIT 1").iloc[0].to_dict()
    brand = str(rest.get("name", "Restoran")).replace(" (demo)", "")
    floor = float(rest.get("margin_floor_pct") or g.margin_floor_pct)
    simulated = simtruth.has_truth()
    # SMS ids and codes are stable per guest and day: a rerun with another budget/seed gets the same SMS back from the
    # service instead of hitting its frequency cap.
    base_id = f"wb-{as_of:%Y%m%d}"
    run_id = f"{base_id}-s{P.seed}-{P.truth_mix}"
    chans = channels or get_channels(P.use_services)
    sms_ch = chans["sms"]
    kinds = {"sms": getattr(sms_ch, "kind", "service")}
    sim_now = datetime.combine(as_of.date(), datetime.min.time()).replace(hour=SEND_HOUR, tzinfo=TZ)
    log(f"[1/3] lapsed guests as of {as_of:%Y-%m-%d} (SMS channel: {kinds['sms']})")

    # ---------------------------------------------------------------- 1. lapsed guests
    lapsed = find_lapsed(as_of, min_orders=P.min_orders, overdue_x=P.overdue_x, min_days=P.min_days,
                         max_days=P.max_days)
    seg_counts = segment_counts(lapsed)
    if lapsed.empty:
        return {"error": "no lapsed guests found"}
    if simulated:
        truth = simtruth.assign(lapsed, seed=P.seed, mix=P.truth_mix)
        lapsed = lapsed.merge(truth.drop(columns=["fav_dish", "home_branch"]), on="guest_ref", how="left")

    # ---------------------------------------------------------------- 2. SMS offer vs control groups
    offers = size_offers(lapsed, as_of, floor, g.max_discount_pct, prices.cost("sms"))
    L = lapsed.merge(offers, on="guest_ref", how="left")
    L["floor_ok"] = L.floor_ok.fillna(False).astype(bool)
    reach = L.consent_sms & ~L.opted_out_sms
    cap = controls.FrequencyCap()
    tot, sms_n = cap.counts(sim_now, exclude_run=run_id)
    capped = L.guest_ref.map(lambda x: tot[x] >= cap.total_per_week or sms_n[x] >= cap.sms_per_week)
    excluded = {"no_sms_consent_or_opted_out": int((~reach).sum()),
                "margin_floor_blocks_every_discount": int((reach & ~L.floor_ok).sum()),
                "frequency_cap": int((reach & L.floor_ok & capped).sum())}
    E = L[reach & L.floor_ok & ~capped].copy()
    E["ratio"] = E.exp_profit / (E.exp_spend + 500.0)
    E = E.sort_values(["ratio", "spend_total"], ascending=False).reset_index(drop=True)
    ctrl = controls.local_control(KIND, len(E), P.control_share, exclude_run=run_id)
    E["arm"] = [("global_control" if controls.in_global_control(x) else
                 "control" if controls.in_local_control(run_id, x, ctrl["share"]) else "treated")
                for x in E.guest_ref]

    until = (as_of + timedelta(days=P.window_days - 1)).strftime("%d.%m")
    valid_to = (sim_now + timedelta(days=P.window_days)).replace(hour=23, minute=0)
    sel, spend_plan = [], 0.0
    for r in E.to_dict("records"):
        code = _code(base_id, r["guest_ref"])
        msg = render("winback", r["language"], brand=brand, dish=r.get("fav_dish") or "Osh", d=int(r["discount_pct"]),
                     code=code, until=until)
        req = {
            "request_id": _rid(base_id, r["guest_ref"], "sms"), "restaurant_id": rest["restaurant_id"],
            "restaurant_name": brand, "campaign_id": base_id, "purpose": "offer",
            "variant": "A" if r["arm"] == "treated" else "control", "guest_ref": r["guest_ref"], "channel": "sms",
            "language": r["language"], "message": msg,
            "offer": {"promo_code": code, "discount_pct": int(r["discount_pct"]), "dish": r.get("fav_dish"),
                      "valid_from": sim_now.isoformat(), "valid_to": valid_to.isoformat()},
            "send_at": sim_now.isoformat(), "consent": {"sms": bool(r["consent_sms"]), "call": False},
            "dry_run": P.dry_run,
        }
        if P.dry_run:
            req["simulate"] = {"now": sim_now.isoformat()}
        # the budget stop is checked for every arm (same population in treated and both controls); only treated spend
        exp = float(r["exp_spend"])
        if spend_plan + exp > P.budget_uzs:
            break
        if r["arm"] == "treated":
            spend_plan += exp
        sel.append((r, req))
    n_arm = Counter(r["arm"] for r, _ in sel)
    log(f"[2/3] {n_arm['treated']} SMS + {n_arm['control']} local control ({ctrl['rule']}) + "
        f"{n_arm['global_control']} global control (planned spend {int(spend_plan):,} so'm)")

    guests: list[dict] = []
    sms_status = Counter()
    contacts = []
    for r, req in sel:
        row = {"guest_ref": r["guest_ref"], "segment": r["lapse_type"], "language": r["language"],
               "home_branch": r.get("home_branch"), "fav_dish": r.get("fav_dish"), "n_orders": int(r["n_orders"]),
               "median_gap": float(r["median_gap"]), "recency_days": int(r["recency_days"]),
               "overdue": round(float(r["overdue"]), 1), "spend_total": int(r["spend_total"] or 0),
               "aov": int(r["aov_est"]), "margin_est": round(float(r["margin_est"]), 4), "arm": r["arm"],
               "discount_pct": int(r["discount_pct"]),
               "promo_code": req["offer"]["promo_code"] if r["arm"] == "treated" else None,
               "message": req["message"] if r["arm"] == "treated" else None,
               "request_id_sms": req["request_id"], "model_uplift": round(float(r["model_uplift"]), 4)}
        if simulated:
            row |= {"true_reason": r["true_reason"], "price_sensitivity": round(float(r["price_sensitivity"]), 3),
                    "p0_true": float(r["p0_true"])}
        if r["arm"] == "treated":
            res = sms_ch.send(req)
            row |= {"sms_status": res.get("status"), "sms_reason": res.get("reason"),
                    "sms_cost": int(res.get("cost_uzs") or 0), "sms_dry_run": bool(res.get("dry_run", True))}
            sms_status[res.get("status")] += 1
            if res.get("status") in DELIVERED:
                contacts.append((r["guest_ref"], "sms", sim_now.isoformat()))
        else:
            row |= {"sms_status": f"{r['arm']}_held_out", "sms_reason": r["arm"], "sms_cost": 0}
        guests.append(row)
    cstore.record_contacts(run_id, KIND, contacts)

    # return window (simulator: drawn from the hidden truth; real data: matched from orders by promo code)
    true_lift = []
    for row in guests:
        treated = row["arm"] == "treated"
        got_it = treated and row["sms_status"] in DELIVERED
        if simulated:
            p = simtruth.p_return_sms(row["true_reason"], row["discount_pct"], row["price_sensitivity"],
                                      row["p0_true"], got_it)
            ret, red, day = simtruth.returned_sms(row["guest_ref"], P.seed, p)
            if treated:
                true_lift.append(p - row["p0_true"])
        else:
            ret, red, day = False, False, None
        row["returned"] = bool(ret)
        row["redeemed"] = bool(red and treated)
        row["return_day"] = day if ret else None
        row["discount_cost"] = int(round(row["aov"] * row["discount_pct"] / 100 / 100) * 100) if row["redeemed"] else 0
        # the shared measurement row (campaigns.measure): one order in the window if the guest came back
        row |= {"day_orders": int(ret), "subtotal_uzs": row["aov"] if ret else 0,
                "discount_uzs": row["discount_cost"],
                "margin_uzs": int(row["aov"] * row["margin_est"] - row["discount_cost"]) if ret else 0,
                "channel_cost_uzs": row["sms_cost"], "used_code": row["redeemed"]}

    df = pd.DataFrame(guests)
    local = measure.local_effect(df, floor)
    glob = measure.global_effect(df)
    rates = {"all": _rates(guests)}
    for seg in ("abrupt", "fading"):
        rates[seg] = _rates([x for x in guests if x["segment"] == seg])
    if rates["abrupt"].get("_se") is not None and rates["fading"].get("_se") is not None:
        dl = rates["fading"]["_lift"] - rates["abrupt"]["_lift"]
        se = math.sqrt(rates["fading"]["_se"] ** 2 + rates["abrupt"]["_se"] ** 2)
        rates["segment_difference"] = {"fading_minus_abrupt_pp": round(100 * dl, 1),
                                       "ci90_pp": [round(100 * (dl - 1.645 * se), 1), round(100 * (dl + 1.645 * se), 1)],
                                       "significant": bool(abs(dl) > 1.645 * se)}
    a = rates["all"]
    if a["lift_pp"] is not None:
        log(f"[3/3] after {P.window_days} days: returned {a['treated_rate']:.1%} vs control "
            f"{a['control_rate']:.1%} ({a['lift_pp']:+.1f} pp)")
    else:
        log(f"[3/3] after {P.window_days} days: returned {a['treated_rate']:.1%} (no local control: effect proven)")

    truth = None
    if simulated and true_lift:
        tl = 100 * float(np.mean(true_lift))
        ci = (local or {}).get("uplift_ci95_pp")
        truth = {"true_uplift_pp": round(tl, 2), "measured_uplift_pp": (local or {}).get("uplift_pp"),
                 "measured_ci95_pp": ci, "true_inside_ci": bool(ci[0] <= tl <= ci[1]) if ci else None,
                 "true_incremental_returns": round(tl / 100 * n_arm["treated"], 1),
                 "truth_assumption": P.truth_mix}

    spent = a["cost_uzs"]
    summary = {
        "run_id": run_id, "kind": KIND, "title": "Win-back SMS", "campaign_id": base_id, "as_of": str(as_of.date()),
        "restaurant": brand, "dry_run": P.dry_run, "simulated": simulated, "channels": kinds, "params": asdict(P),
        "lapsed": seg_counts, "excluded": excluded,
        "control": {"share": ctrl["share"], "rule": ctrl["rule"], "reason": ctrl["reason"],
                    "evidence": ctrl.get("evidence"), "treated": n_arm["treated"], "local_control": n_arm["control"],
                    "global_control": n_arm["global_control"], "global_share": controls.GLOBAL_CONTROL_SHARE},
        "frequency_cap": cap.describe(),
        "budget_uzs": P.budget_uzs, "planned_spend_uzs": int(spend_plan), "actual_spend_uzs": spent,
        "overrun_uzs": max(0, spent - P.budget_uzs), "sms_statuses": dict(sms_status), "window_days": P.window_days,
        "discounts": dict(Counter(x["discount_pct"] for x in guests if x["arm"] == "treated")),
        "rates": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in rates.items()},
        "results": {"local": local, "global": glob}, "truth": truth,
        "sim_clock": {"sms_at": sim_now.isoformat()},
    }
    cstore.save_run(run_id, KIND, asdict(P), summary, guests)
    log(f"saved run {run_id}")
    return summary


def latest() -> dict | None:
    r = cstore.latest(KIND)
    return r["summary"] if r else None


def run_guests(run_id: str) -> list[dict]:
    return cstore.run_guests(run_id)
