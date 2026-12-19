"""The win-back funnel, steps 1-5, end to end (dry-run by default):

1. find lapsed guests by their own rhythm, tag abrupt / fading;
2. wave 1: SMS with a unique promo code, discount sized by the planner's profit formula under the margin floor,
   within the owner's budget (SMS cost + discounts on redemption + a reserve for wave 2), random control group;
   after the return window: return rate vs control per segment, cost per returned guest;
3. wave 2: AI interview call (purpose "interview", no discount) to non-responders with call consent, ranked by
   past value, within the remaining budget, with a small holdout that is not called;
4. the call service extracts a structured insight from each transcript (Claude or keywords);
5. the manager report (see report.py).

Simulator only: returns are drawn from the hidden truth (simtruth.py) and the interview answers come from the
same hidden reason, so the report can be checked against the truth.
"""
from __future__ import annotations

import hashlib
import math
import uuid
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..analytics import models
from ..analytics.planner import _code, score_guests
from ..config import TZ, ChannelPrices, Guardrails
from ..outreach.messages import render
from . import simtruth, store
from .channels import get_channels
from .lapse import find_lapsed, segment_counts
from .reasons import REASONS

OFFER_DISCOUNTS = (10, 15, 20)
SEND_HOUR = 11  # simulated send time, inside 09:00-18:00


@dataclass
class FunnelParams:
    budget_uzs: int = 1_000_000
    call_reserve_share: float = 0.15
    control_share: float = 0.20
    holdout_share: float = 0.10
    window_days: int = 7
    seed: int = 7
    truth_mix: str = "segment"      # simulator assumption: segment | neutral
    min_orders: int = 4
    overdue_x: float = 3.0
    min_days: int = 14
    max_days: int = 180
    dry_run: bool = True
    use_services: bool = True


def _u(key: str) -> float:
    return int(hashlib.sha256(key.encode()).hexdigest()[:13], 16) / 16 ** 13


def _rid(campaign_id: str, guest_ref: str, wave: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"qayt:{campaign_id}:{wave}:{guest_ref}"))


def _rate_stats(n_t: int, r_t: int, n_c: int, r_c: int) -> dict:
    pt = r_t / n_t if n_t else 0.0
    pc = r_c / n_c if n_c else 0.0
    se = math.sqrt(pt * (1 - pt) / max(n_t, 1) + pc * (1 - pc) / max(n_c, 1))
    lift = pt - pc
    return {"treated": n_t, "treated_returned": r_t, "treated_rate": round(pt, 4),
            "control": n_c, "control_returned": r_c, "control_rate": round(pc, 4),
            "lift_pp": round(100 * lift, 1), "ci90_pp": [round(100 * (lift - 1.645 * se), 1),
                                                         round(100 * (lift + 1.645 * se), 1)],
            "significant": bool(lift - 1.645 * se > 0 or lift + 1.645 * se < 0), "_se": se, "_lift": lift}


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


def run(params: FunnelParams | None = None, *, channels: dict | None = None, log=print) -> dict:
    P = params or FunnelParams()
    g = Guardrails()
    prices = ChannelPrices()
    as_of = models.today()
    rest = db.df("SELECT * FROM restaurants LIMIT 1").iloc[0].to_dict()
    brand = str(rest.get("name", "Restoran")).replace(" (demo)", "")
    floor = float(rest.get("margin_floor_pct") or g.margin_floor_pct)
    simulated = simtruth.has_truth()
    # SMS ids and codes are stable per guest and day (a rerun with another budget/seed/truth gets the same SMS back
    # from the service instead of hitting its frequency cap); interview calls depend on the hidden truth, so each
    # (seed, truth) variant has its own campaign and, in dry-run, its own simulated fortnight for the calls.
    base_id = f"wb-{as_of:%Y%m%d}"
    run_id = f"{base_id}-s{P.seed}-{P.truth_mix}"
    campaign_id = run_id
    default_variant = (P.seed, P.truth_mix) == (FunnelParams.seed, FunnelParams.truth_mix)
    call_offset = 0 if default_variant else 14 * (1 + int(hashlib.sha256(run_id.encode()).hexdigest()[:6], 16) % 50)
    chans = channels or get_channels(P.use_services)
    kinds = {k: getattr(v, "kind", "service") for k, v in chans.items()}
    sim_now1 = datetime.combine(as_of.date(), datetime.min.time()).replace(hour=SEND_HOUR, tzinfo=TZ)
    sim_now2 = sim_now1 + timedelta(days=P.window_days + 1 + call_offset)
    log(f"[1/5] lapsed guests as of {as_of:%Y-%m-%d} (channels: sms={kinds['sms']}, call={kinds['call']})")

    # ---------------------------------------------------------------- 1. lapsed guests
    lapsed = find_lapsed(as_of, min_orders=P.min_orders, overdue_x=P.overdue_x, min_days=P.min_days,
                         max_days=P.max_days)
    seg_counts = segment_counts(lapsed)
    if lapsed.empty:
        return {"error": "no lapsed guests found"}
    if simulated:
        truth = simtruth.assign(lapsed, seed=P.seed, mix=P.truth_mix)
        lapsed = lapsed.merge(truth.drop(columns=["fav_dish", "home_branch"]), on="guest_ref", how="left")

    # ---------------------------------------------------------------- 2. wave 1: SMS offer
    reserve = int(P.budget_uzs * P.call_reserve_share)
    budget1 = P.budget_uzs - reserve
    offers = size_offers(lapsed, as_of, floor, g.max_discount_pct, prices.cost("sms"))
    L = lapsed.merge(offers, on="guest_ref", how="left")
    L["floor_ok"] = L.floor_ok.fillna(False).astype(bool)
    reach = L.consent_sms & ~L.opted_out_sms
    excluded = {"no_sms_consent_or_opted_out": int((~reach).sum()),
                "margin_floor_blocks_every_discount": int((reach & ~L.floor_ok).sum())}
    E = L[reach & L.floor_ok].copy()
    E["ratio"] = E.exp_profit / (E.exp_spend + 500.0)
    E = E.sort_values(["ratio", "spend_total"], ascending=False).reset_index(drop=True)
    E["arm1"] = np.where([_u(f"ctrl:{P.seed}:{x}") < P.control_share for x in E.guest_ref], "control", "sms")

    until = (as_of + timedelta(days=P.window_days - 1)).strftime("%d.%m")
    valid_to = (sim_now1 + timedelta(days=P.window_days)).replace(hour=23, minute=0)
    sel, spend_plan = [], 0.0
    sms_ch = chans["sms"]
    for r in E.to_dict("records"):
        code = _code(base_id, r["guest_ref"])
        msg = render("winback", r["language"], brand=brand, dish=r.get("fav_dish") or "Osh", d=int(r["discount_pct"]),
                     code=code, until=until)
        req = {
            "request_id": _rid(base_id, r["guest_ref"], "sms"), "restaurant_id": rest["restaurant_id"],
            "restaurant_name": brand, "campaign_id": base_id, "purpose": "offer",
            "variant": "control" if r["arm1"] == "control" else "A", "guest_ref": r["guest_ref"], "channel": "sms",
            "language": r["language"], "message": msg,
            "offer": {"promo_code": code, "discount_pct": int(r["discount_pct"]), "dish": r.get("fav_dish"),
                      "valid_from": sim_now1.isoformat(), "valid_to": valid_to.isoformat()},
            "send_at": sim_now1.isoformat(), "consent": {"sms": bool(r["consent_sms"]), "call": bool(r["consent_call"])},
            "dry_run": P.dry_run,
        }
        if P.dry_run:
            req["simulate"] = {"now": sim_now1.isoformat()}
        cost = 0
        if r["arm1"] == "sms":
            cost = int(sms_ch.estimate_cost(req) or prices.cost("sms"))
            exp = cost + float(r["exp_spend"]) - prices.cost("sms")
            if spend_plan + exp > budget1:
                break
            spend_plan += exp
        sel.append((r, req, cost))
    log(f"[2/5] wave 1: {sum(1 for s in sel if s[0]['arm1'] == 'sms')} SMS + "
        f"{sum(1 for s in sel if s[0]['arm1'] == 'control')} control (planned spend {int(spend_plan):,} so'm)")

    guests: list[dict] = []
    sms_status = Counter()
    for r, req, est in sel:
        row = {"guest_ref": r["guest_ref"], "segment": r["lapse_type"], "language": r["language"],
               "home_branch": r.get("home_branch"), "fav_dish": r.get("fav_dish"), "n_orders": int(r["n_orders"]),
               "median_gap": float(r["median_gap"]), "recency_days": int(r["recency_days"]),
               "overdue": round(float(r["overdue"]), 1), "spend_total": int(r["spend_total"] or 0),
               "aov": int(r["aov_est"]), "arm1": r["arm1"], "discount_pct": int(r["discount_pct"]),
               "promo_code": req["offer"]["promo_code"] if r["arm1"] == "sms" else None,
               "request_id_sms": req["request_id"], "consent_call": bool(r["consent_call"] and not r["opted_out_call"]),
               "model_uplift": round(float(r["model_uplift"]), 4)}
        if simulated:
            row |= {"true_reason": r["true_reason"], "wants_callback_true": bool(r["wants_callback"]),
                    "approx_date": r["approx_date"], "price_sensitivity": round(float(r["price_sensitivity"]), 3),
                    "p0_true": float(r["p0_true"])}
        if r["arm1"] == "sms":
            res = sms_ch.send(req)
            row |= {"sms_status": res.get("status"), "sms_reason": res.get("reason"),
                    "sms_cost": int(res.get("cost_uzs") or 0), "sms_dry_run": bool(res.get("dry_run", True))}
            sms_status[res.get("status")] += 1
        else:
            row |= {"sms_status": "control_held_out", "sms_reason": "control_group", "sms_cost": 0}
        guests.append(row)

    # return window (simulator: drawn from the hidden truth; real data: matched from orders by promo code)
    delivered = {"sent", "delivered", "queued"}
    for row in guests:
        treated = row["arm1"] == "sms"
        got_it = treated and row["sms_status"] in delivered
        if simulated:
            p = simtruth.p_return_sms(row["true_reason"], row["discount_pct"], row["price_sensitivity"],
                                      row["p0_true"], got_it)
            ret, red, day = simtruth.returned_sms(row["guest_ref"], P.seed, p)
        else:
            ret, red, day = False, False, None
        row["returned"] = bool(ret)
        row["redeemed"] = bool(red and treated)
        row["return_day"] = day if ret else None
        row["discount_cost"] = int(round(row["aov"] * row["discount_pct"] / 100 / 100) * 100) if row["redeemed"] else 0

    def wave1_stats(rows: list[dict]) -> dict:
        t = [x for x in rows if x["arm1"] == "sms"]
        c = [x for x in rows if x["arm1"] == "control"]
        s = _rate_stats(len(t), sum(x["returned"] for x in t), len(c), sum(x["returned"] for x in c))
        sms_cost = sum(x.get("sms_cost", 0) for x in t)
        disc_cost = sum(x["discount_cost"] for x in t)
        total = sms_cost + disc_cost
        extra = s["_lift"] * len(t)
        s |= {"sms_cost_uzs": sms_cost, "discount_cost_uzs": disc_cost, "cost_uzs": total,
              "cost_per_returned_uzs": int(total / s["treated_returned"]) if s["treated_returned"] else None,
              "extra_returned": round(extra, 1),
              "cost_per_extra_returned_uzs": int(total / extra) if extra > 0.5 else None}
        return s

    w1 = {"all": wave1_stats(guests)}
    for seg in ("abrupt", "fading"):
        w1[seg] = wave1_stats([x for x in guests if x["segment"] == seg])
    # does the coupon work differently by segment? difference of lifts with a 90% interval
    if w1["abrupt"]["treated"] and w1["fading"]["treated"]:
        dl = w1["fading"]["_lift"] - w1["abrupt"]["_lift"]
        se = math.sqrt(w1["fading"]["_se"] ** 2 + w1["abrupt"]["_se"] ** 2)
        w1["segment_difference"] = {"fading_minus_abrupt_pp": round(100 * dl, 1),
                                    "ci90_pp": [round(100 * (dl - 1.645 * se), 1), round(100 * (dl + 1.645 * se), 1)],
                                    "significant": bool(abs(dl) > 1.645 * se)}
    log(f"[2/5] after {P.window_days} days: returned {w1['all']['treated_rate']:.1%} vs control "
        f"{w1['all']['control_rate']:.1%} ({w1['all']['lift_pp']:+.1f} pp)")

    # ---------------------------------------------------------------- 3. wave 2: interview calls
    spent1 = w1["all"]["cost_uzs"]
    # the reserve belongs to wave 2 even if redemptions ran over the wave-1 plan (reported as overrun)
    overrun1 = max(0, spent1 - budget1)
    budget2 = reserve + max(0, budget1 - spent1)
    nonresp = [x for x in guests if x["arm1"] == "sms" and x["sms_status"] in delivered and not x["returned"]]
    elig = sorted([x for x in nonresp if x["consent_call"]], key=lambda x: -x["spend_total"])
    call_ch = chans["call"]
    called, holdout, over_budget = [], [], []
    spend2 = 0
    for x in elig:
        if _u(f"hold:{P.seed}:{x['guest_ref']}") < P.holdout_share:
            x["arm2"] = "holdout"
            holdout.append(x)
            continue
        req = {
            "request_id": _rid(campaign_id, x["guest_ref"], "interview"), "restaurant_id": rest["restaurant_id"],
            "restaurant_name": brand, "campaign_id": campaign_id, "purpose": "interview", "variant": "A",
            "guest_ref": x["guest_ref"], "channel": "call", "language": x["language"],
            "message": render("interview_goal", x["language"]), "offer": None, "send_at": sim_now2.isoformat(),
            "consent": {"sms": True, "call": True}, "dry_run": P.dry_run,
        }
        if P.dry_run:
            req["simulate"] = {"now": sim_now2.isoformat()}
            if simulated:
                req["simulate"] |= {"persona": "interview", "reason": x["true_reason"],
                                    "detail": {"dish": x.get("fav_dish"), "branch": x.get("home_branch"),
                                               "approx_date": x.get("approx_date")},
                                    "wants_callback": x["wants_callback_true"]}
        est = int(call_ch.estimate_cost(req) or prices.cost("call"))
        if spend2 + est > budget2:
            x["arm2"] = "not_called_budget"
            over_budget.append(x)
            continue
        spend2 += est
        x["arm2"] = "call"
        x["_req"] = req
        called.append(x)
    for x in nonresp:
        x.setdefault("arm2", "no_call_consent")
    log(f"[3/5] wave 2: {len(nonresp)} non-responders, {len(elig)} with call consent -> {len(called)} calls, "
        f"{len(holdout)} holdout, {len(over_budget)} over budget")

    store.clear_run_insights(run_id)
    call_status, outcomes = Counter(), Counter()
    for x in called:
        req = x.pop("_req")
        res = call_ch.send(req)
        x |= {"request_id_call": req["request_id"], "call_status": res.get("status"), "call_reason": res.get("reason"),
              "call_outcome": res.get("outcome"), "call_cost": int(res.get("cost_uzs") or 0),
              "insight": res.get("insight")}
        call_status[res.get("status")] += 1
        outcomes[res.get("outcome") or "none"] += 1
        if res.get("insight"):
            store.add_insight(res["insight"], guest_ref=x["guest_ref"], origin="funnel", run_id=run_id,
                              request_id=req["request_id"], campaign_id=campaign_id, true_reason=x.get("true_reason"))
    # after the call: second window (simulator), called vs holdout
    if simulated:
        for x in called + holdout:
            answered = x.get("call_status") == "completed" and x.get("call_outcome") == "interviewed"
            wants = bool((x.get("insight") or {}).get("wants_callback"))
            x["returned_after_call"] = simtruth.returned_after_call(x["guest_ref"], P.seed, x["p0_true"], answered, wants)
    answered = [x for x in called if x.get("call_status") == "completed"]
    interviewed = [x for x in called if x.get("insight")]
    w2 = {"non_responders": len(nonresp), "with_call_consent": len(elig), "called": len(called),
          "holdout": len(holdout), "not_called_budget": len(over_budget), "answered": len(answered),
          "interviewed": len(interviewed), "statuses": dict(call_status), "outcomes": dict(outcomes),
          "call_cost_uzs": sum(x.get("call_cost", 0) for x in called),
          "wants_callback": sum(bool((x.get("insight") or {}).get("wants_callback")) for x in interviewed),
          "opt_outs": outcomes.get("opt_out", 0)}
    if simulated and (called or holdout):
        w2["returned_after_call"] = {
            "called": sum(x.get("returned_after_call", False) for x in called),
            "holdout": sum(x.get("returned_after_call", False) for x in holdout)}
    log(f"[4/5] calls: {len(answered)} answered, {len(interviewed)} gave a reason "
        f"(extractor: {Counter((x['insight'] or {}).get('source') for x in interviewed).most_common()})")

    # ---------------------------------------------------------------- proof (simulator): recovered vs true mix
    proof = None
    if simulated and interviewed:
        true = Counter(x["true_reason"] for x in interviewed)
        est = Counter(x["insight"]["reason"] for x in interviewed)
        n = len(interviewed)
        tvd = 0.5 * sum(abs(est[r] / n - true[r] / n) for r in REASONS)
        acc = sum(x["insight"]["reason"] == x["true_reason"] for x in interviewed) / n
        all_nonresp_true = Counter(x["true_reason"] for x in nonresp)
        nn = max(1, len(nonresp))
        tvd_pop = 0.5 * sum(abs(est[r] / n - all_nonresp_true[r] / nn) for r in REASONS)
        proof = {"interviews": n, "per_call_accuracy": round(acc, 3), "mix_overlap": round(1 - tvd, 3),
                 "mix_overlap_all_non_responders": round(1 - tvd_pop, 3),
                 "true_mix": {r: true[r] for r in REASONS if true[r]},
                 "recovered_mix": {r: est[r] for r in REASONS if est[r]},
                 "truth_assumption": P.truth_mix}

    total_cost = spent1 + w2["call_cost_uzs"]
    summary = {
        "run_id": run_id, "campaign_id": campaign_id, "as_of": str(as_of.date()), "restaurant": brand,
        "dry_run": P.dry_run, "simulated": simulated, "channels": kinds, "params": asdict(P),
        "lapsed": seg_counts, "excluded": excluded,
        "wave1": {"budget_uzs": budget1, "reserve_uzs": reserve, "planned_spend_uzs": int(spend_plan),
                  "actual_spend_uzs": spent1, "overrun_uzs": overrun1,
                  "sms_statuses": dict(sms_status), "window_days": P.window_days,
                  "results": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in w1.items()},
                  "discounts": dict(Counter(x["discount_pct"] for x in guests if x["arm1"] == "sms"))},
        "wave2": w2, "total_cost_uzs": total_cost, "proof": proof,
        "sim_clock": {"sms_at": sim_now1.isoformat(), "calls_at": sim_now2.isoformat()},
    }
    store.save_run(run_id, campaign_id, asdict(P), summary, guests)
    log(f"[5/5] saved run {run_id}")
    return summary
