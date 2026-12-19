"""Launch a quiet-hours plan: send each offer through its cascade channel (dry-run by default), record contacts for
the weekly cap, then measure against the local and the global control.

Simulator: the day's orders are drawn from the hidden truth (simtruth.py), so results arrive at once and can be
checked against the true effect. Real data: results would be matched from Delever orders by promo code after the slot
(not built yet: the run is saved with results pending).
"""
from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime

import numpy as np
import pandas as pd

from ..analytics.planner import _restaurant
from ..campaigns import measure, store
from ..config import Guardrails
from . import simtruth
from .plan import KIND, load

OK_STATUSES = {"sent", "delivered", "queued"}


def default_channels(use_services: bool = True) -> dict:
    """push and Telegram are sent by Refill itself (dry-run simulated); SMS goes to the SMS service (8701) when it runs,
    else an in-process dry-run fallback. Refill's weekly cap was already applied in the plan."""
    from ..outreach.base import RuleBook
    from ..outreach.channels import PushChannel, TelegramChannel
    from ..winback.channels import get_channels

    rules = RuleBook(cap_count=99)
    sms = get_channels(use_services)["sms"]
    return {"push": PushChannel(rules=rules), "telegram": TelegramChannel(rules=rules), "sms": sms}


def _request(r: dict, rest_id: str, brand: str, campaign_id: str, dry: bool) -> dict:
    offer = {"promo_code": r["promo_code"], "discount_pct": int(r["discount_pct"]) if r["offer_kind"] == "discount" else 0,
             "dish": r.get("dish_id"), "gift": r.get("gift_item"),
             "valid_from": f"{r['send_at'][:10]}T{r['slot_from']:02d}:00:00+05:00",
             "valid_to": f"{r['send_at'][:10]}T{(r['slot_to'] - 1):02d}:59:00+05:00"}
    req = {"request_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"refill:{campaign_id}:{r['guest_ref']}")),
           "restaurant_id": rest_id, "restaurant_name": brand, "campaign_id": campaign_id, "purpose": "offer",
           "variant": "A", "guest_ref": r["guest_ref"], "channel": r["channel"], "language": r["language"],
           "message": r["message"], "offer": offer, "send_at": r["send_at"],
           "consent": {"sms": r["channel"] == "sms", "call": False, r["channel"]: True}, "dry_run": dry}
    if dry:
        req["simulate"] = {"now": r["send_at"]}
    return req


def launch(plan, *, dry_run: bool | None = None, channels: dict | None = None, use_services: bool = True,
           outcome_seed: int | None = None, log=print) -> dict:
    p = load(plan) if isinstance(plan, str) else plan
    if "error" in p:
        return p
    a: pd.DataFrame = p["_assignments"].copy()
    g = Guardrails()
    dry = True if g.dry_run else (g.dry_run if dry_run is None else dry_run)
    rest = _restaurant()
    brand = p.get("restaurant") or str(rest.get("name", "")).replace(" (demo)", "")
    run_id = p["run_key"]
    chans = channels or default_channels(use_services)
    kinds = {k: getattr(v, "kind", type(v).__name__) for k, v in chans.items()}

    # ------------------------------------------------------------------ send (treated only)
    status, costs = Counter(), {}
    contacts = []
    a["send_status"] = None
    a["sent_cost"] = 0
    for i, r in a[a.arm == "treated"].iterrows():
        req = _request(r.to_dict(), rest["restaurant_id"], brand, run_id, dry)
        res = chans[r["channel"]].send(req)
        st = res.get("status")
        status[f"{r['channel']}:{st}"] += 1
        a.at[i, "send_status"] = st
        a.at[i, "sent_cost"] = int(res.get("cost_uzs") or 0)
        if st in OK_STATUSES:
            contacts.append((r["guest_ref"], r["channel"], r["send_at"]))
    store.record_contacts(run_id, KIND, contacts)
    a.loc[a.arm != "treated", "send_status"] = np.where(a.loc[a.arm != "treated", "arm"] == "control",
                                                        "control_held_out", "global_control")
    log(f"[send] {sum(1 for c in contacts)} offers sent (dry-run={dry}): {dict(status)}")

    # ------------------------------------------------------------------ outcomes
    simulated = simtruth.has_truth()
    results: dict = {}
    truth_cmp = None
    if simulated:
        parts, exp_parts = [], []
        seed = p["params"].get("seed", 7) if outcome_seed is None else outcome_seed
        for (b, s_from, s_to), grp in a.groupby(["branch_id", "slot_from", "slot_to"]):
            day = pd.Timestamp(p["day"]).date()
            t = simtruth.truth_frame(grp.guest_ref.tolist(), day, int(s_from), int(s_to))
            got = ((grp.arm == "treated") & grp.send_status.isin(OK_STATUSES)).to_numpy()
            d_eq = grp.discount_pct.to_numpy().astype(float)
            chs = grp.cascade_channel.fillna("push").to_numpy()
            o = simtruth.draw(t, got, d_eq, chs, seed=int(seed) * 1000 + hash_branch(b))
            parts.append(o.assign(branch_id=b))
            tr = (grp.arm == "treated").to_numpy()
            if tr.any():
                e = simtruth.expected_effect(t[tr].reset_index(drop=True), d_eq[tr], chs[tr])
                exp_parts.append({k: float(v.sum()) for k, v in e.items()})
        out = pd.concat(parts, ignore_index=True)
        a = a.merge(out.drop(columns=["branch_id"]), on="guest_ref", how="left")
        a["subtotal_uzs"] = a.day_orders * a.aov
        a["discount_uzs"] = np.where(a.used_code, a.cost_per_order, 0)
        a["margin_uzs"] = a.day_orders * a.aov * a.margin_est - a.discount_uzs
        a["channel_cost_uzs"] = np.where(a.arm == "treated", a.sent_cost, 0)
        floor = float(p["margin_floor_pct"])
        local = measure.local_effect(a, floor)
        glob = measure.global_effect(a)
        by_tier = {}
        for tname in ("high", "medium"):
            sub = a[a.tier == tname]
            le = measure.local_effect(sub, floor) if (sub.arm == "treated").any() else None
            if le and le.get("primary"):
                by_tier[tname] = {"treated": le["treated"], "control": le["control"], "uplift_pp": le["uplift_pp"],
                                  "uplift_ci95_pp": le["uplift_ci95_pp"],
                                  "incremental_orders": le["incremental_orders"]["value"]}
        by_branch = {}
        for b, sub in a.groupby("branch_id"):
            le = measure.local_effect(sub, floor)
            if le and le.get("primary"):
                by_branch[b] = {"treated": le["treated"], "control": le["control"],
                                "incremental_orders": le["incremental_orders"]["value"],
                                "slot_orders_extra": le["slot_orders_extra"]["value"],
                                "cannibalized_orders": le["cannibalized_orders"]["value"],
                                "incremental_margin_uzs": le["incremental_margin_uzs"]["value"]}
        results = {"local": local, "global": glob, "by_tier": by_tier, "by_branch": by_branch}
        if exp_parts:
            tot = {k: sum(x[k] for x in exp_parts) for k in exp_parts[0]}
            n_t = int((a.arm == "treated").sum())
            truth_cmp = {"true_incremental_orders": round(tot["day"], 1), "true_slot_orders": round(tot["slot"], 1),
                         "true_cannibalized_orders": round(tot["cannibalized"], 1),
                         "true_uplift_pp": round(100 * tot["day"] / max(n_t, 1), 2),
                         "true_slot_uplift_pp": round(100 * tot["slot"] / max(n_t, 1), 2)}
            if local and local.get("primary"):
                truth_cmp["measured_uplift_pp"] = local["uplift_pp"]
                truth_cmp["measured_ci95_pp"] = local["uplift_ci95_pp"]
                lo, hi = local["uplift_ci95_pp"]
                truth_cmp["true_inside_ci"] = bool(lo <= truth_cmp["true_uplift_pp"] <= hi)
        log(f"[measure] simulated day: {int(a.day_orders.sum())} orders among {len(a)} guests")
    else:
        results = {"pending": "results are matched from Delever orders by promo code after the slot (not built yet)"}

    summary = {
        "run_id": run_id, "kind": KIND, "plan_id": p["plan_id"], "title": f"Bo'sh soatlar {p['day']}",
        "as_of": p["as_of"], "day": p["day"], "when": p["when"], "restaurant": brand, "dry_run": dry,
        "simulated": simulated, "channels": kinds, "sends": dict(status), "sent": len(contacts),
        "plan": {k: v for k, v in p.items() if k not in ("_assignments",)},
        "results": results, "truth": truth_cmp, "finished_at": datetime.now().isoformat(timespec="seconds"),
    }
    keep = ["guest_ref", "arm", "branch_id", "branch", "channel", "cascade_channel", "language", "segment", "tier",
            "sens_pp", "offer_kind", "discount_pct", "gift_item", "dish_id", "offer", "promo_code", "message", "fit",
            "p_day", "q_slot", "aov", "exp_induced", "exp_shift", "exp_margin", "slot", "send_at", "send_status",
            "sent_cost", "day_orders", "slot_orders", "used_code", "margin_uzs", "discount_uzs"]
    rows = [{k: _py(v) for k, v in r.items()} for r in a[[c for c in keep if c in a.columns]].to_dict("records")]
    store.save_run(run_id, KIND, p["params"], summary, rows)
    log(f"[saved] run {run_id}")
    return summary


def _py(v):
    """numpy scalars -> plain Python for JSON; NaN -> None."""
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and v != v:
        return None
    return v


def hash_branch(b: str) -> int:
    return sum(ord(c) for c in b) % 997
