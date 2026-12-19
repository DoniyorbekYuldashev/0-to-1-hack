"""Measurement shared by every campaign (per-guest outcome rows -> effects with intervals).

Each guest row carries: arm (treated | control | global_control), day_orders (orders in the campaign window),
optionally slot_orders (orders inside the offer's hours), subtotal_uzs, margin_uzs (subtotal - food cost - courier -
discount, summed over the guest's orders in the window), discount_uzs, channel_cost_uzs (treated only), used_code.

- Local effect: treated vs the campaign's own control. Incremental orders = (orders per treated guest - per control
  guest) x treated guests. Cannibalization (quiet hours) = extra orders inside the slot minus extra orders overall:
  orders that would have happened anyway at full price at another hour. Incremental margin = margin difference x
  treated guests - channel costs (the discount is already inside margin_uzs, also on orders that would have come).
- Global effect: targeted guests outside the global control vs targeted guests inside it (never contacted).
- Guardrail: margin of campaign orders (orders that used the code) as a share of their subtotal, vs the owner's floor.
Intervals: normal approximation, 95%.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import store

Z95 = 1.959963984540054


def diff(t: np.ndarray, c: np.ndarray) -> dict:
    t, c = np.asarray(t, float), np.asarray(c, float)
    if len(t) == 0 or len(c) == 0:
        return {"n_treated": int(len(t)), "n_control": int(len(c)), "mean_treated": float(t.mean()) if len(t) else None,
                "mean_control": float(c.mean()) if len(c) else None, "diff": None, "se": None}
    vt = t.var(ddof=1) if len(t) > 1 else 0.0
    vc = c.var(ddof=1) if len(c) > 1 else 0.0
    se = math.sqrt(vt / len(t) + vc / len(c))
    d = float(t.mean() - c.mean())
    return {"n_treated": int(len(t)), "n_control": int(len(c)), "mean_treated": float(t.mean()),
            "mean_control": float(c.mean()), "diff": d, "se": se,
            "ci95": [d - Z95 * se, d + Z95 * se], "significant": bool(abs(d) > Z95 * se)}


def _scaled(d: dict, n: int, cost: float = 0.0, digits: int = 1) -> dict:
    """A per-guest difference scaled to n guests, minus a known cost."""
    if d.get("diff") is None:
        return {"value": None, "ci95": None}
    v = d["diff"] * n - cost
    lo, hi = d["ci95"][0] * n - cost, d["ci95"][1] * n - cost
    return {"value": round(v, digits), "ci95": [round(lo, digits), round(hi, digits)], "significant": d["significant"]}


def guardrail(rows: pd.DataFrame, floor: float) -> dict:
    """Margin of campaign orders (treated guests' orders that used the code)."""
    t = rows[(rows.arm == "treated") & rows.get("used_code", pd.Series(False, index=rows.index)).astype(bool)]
    sub = float(t.subtotal_uzs.sum()) if len(t) else 0.0
    m = float(t.margin_uzs.sum()) / sub if sub else None
    return {"campaign_orders": int(t.day_orders.sum()) if len(t) else 0, "margin_pct": None if m is None else round(m, 4),
            "floor_pct": floor, "ok": None if m is None else bool(m >= floor - 1e-9)}


def local_effect(rows: pd.DataFrame, floor: float) -> dict | None:
    t = rows[rows.arm == "treated"]
    c = rows[rows.arm == "control"]
    if t.empty:
        return None
    n = len(t)
    ch_cost = float(t.channel_cost_uzs.sum()) if "channel_cost_uzs" in t else 0.0
    out = {"treated": n, "control": int(len(c)), "channel_cost_uzs": int(ch_cost),
           "discount_cost_uzs": int(t.discount_uzs.sum()) if "discount_uzs" in t else 0,
           "guardrail": guardrail(rows, floor)}
    if c.empty:
        out["note"] = "no local control in this run (effect proven earlier): see the global control"
        return out
    day = diff(t.day_orders, c.day_orders)
    out["primary"] = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in day.items() if k != "ci95"}
    out["order_rate_treated"] = round(day["mean_treated"], 4)
    out["order_rate_control"] = round(day["mean_control"], 4)
    out["uplift_pp"] = round(100 * day["diff"], 2)
    out["uplift_ci95_pp"] = [round(100 * x, 2) for x in day["ci95"]]
    out["incremental_orders"] = _scaled(day, n)
    mg = diff(t.margin_uzs, c.margin_uzs)
    out["incremental_margin_uzs"] = _scaled(mg, n, ch_cost, digits=0)
    if "slot_orders" in rows:
        sl = diff(t.slot_orders, c.slot_orders)
        out["slot_uplift_pp"] = round(100 * sl["diff"], 2)
        out["slot_orders_extra"] = _scaled(sl, n)
        # orders that moved into the slot from other hours of the same day (would have come anyway, at full price)
        cann = (t.slot_orders - t.day_orders).to_numpy(float), (c.slot_orders - c.day_orders).to_numpy(float)
        cd = diff(*cann)
        out["cannibalized_orders"] = _scaled(cd, n)
        extra = out["slot_orders_extra"]["value"] or 0.0
        out["cannibalized_share"] = round(out["cannibalized_orders"]["value"] / extra, 3) if extra > 0.5 else None
    return out


def global_effect(rows: pd.DataFrame) -> dict | None:
    gc = rows[rows.arm == "global_control"]
    tg = rows[rows.arm.isin(["treated", "control"])]
    if gc.empty or tg.empty:
        return None
    n = len(tg)
    ch_cost = float(rows.loc[rows.arm == "treated", "channel_cost_uzs"].sum()) if "channel_cost_uzs" in rows else 0.0
    o = diff(tg.day_orders, gc.day_orders)
    m = diff(tg.margin_uzs, gc.margin_uzs)
    return {"targeted": n, "global_control": int(len(gc)),
            "incremental_orders": _scaled(o, n), "incremental_margin_uzs": _scaled(m, n, ch_cost, digits=0),
            "_var_orders": (o["se"] * n) ** 2 if o.get("se") is not None else None,
            "_var_margin": (m["se"] * n) ** 2 if m.get("se") is not None else None}


def earned(kinds: tuple[str, ...] | None = None) -> dict:
    """'Refill earned you': every run's targeted guests vs the 5% global control, summed (intervals add in variance)."""
    items, o_sum, m_sum, o_var, m_var = [], 0.0, 0.0, 0.0, 0.0
    for r in store.runs():
        if kinds and r["kind"] not in kinds:
            continue
        g = ((r.get("summary") or {}).get("results") or {}).get("global")
        if not g or g["incremental_orders"]["value"] is None:
            continue
        o, mg = g["incremental_orders"]["value"], g["incremental_margin_uzs"]["value"]
        o_sum += o
        m_sum += mg
        o_var += g.get("_var_orders") or 0.0
        m_var += g.get("_var_margin") or 0.0
        items.append({"run_id": r["run_id"], "kind": r["kind"], "title": (r["summary"] or {}).get("title"),
                      "incremental_orders": o, "incremental_margin_uzs": mg,
                      "simulated": bool((r["summary"] or {}).get("simulated"))})
    so, sm = math.sqrt(o_var), math.sqrt(m_var)
    return {"runs": len(items), "incremental_orders": round(o_sum, 1),
            "incremental_orders_ci95": [round(o_sum - Z95 * so, 1), round(o_sum + Z95 * so, 1)],
            "incremental_margin_uzs": int(round(m_sum)),
            "incremental_margin_ci95_uzs": [int(m_sum - Z95 * sm), int(m_sum + Z95 * sm)],
            "items": items, "simulated": any(i["simulated"] for i in items),
            "method": "targeted guests vs the 5% global control that never receives campaigns; margin after "
                      "discounts and channel costs"}


def public(results: dict) -> dict:
    """Drop private helper fields (variances) before JSON output."""
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if not str(k).startswith("_")}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x

    return clean(results)
