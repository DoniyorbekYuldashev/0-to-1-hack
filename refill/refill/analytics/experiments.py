"""Measure real campaign effects against a control group; wasted discount when there was none.

Real effect = n_contacted x (mean net value per contacted guest - mean net value per control guest),
where a guest's net value in the 7-day window = sum over orders of (subtotal - food cost - courier
- discount) minus the channel cost. This counts incremental orders, discounts given to guests who would
have come anyway (cannibalization) and channel costs. 95% CI by bootstrap.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import db
from ..config import CAMPAIGN_WINDOW_DAYS
from . import models
from .guests import guest_features


def _outcomes(campaign_id: str, con=None) -> tuple[pd.DataFrame, dict]:
    c = db.df("SELECT * FROM campaigns WHERE campaign_id = ?", [campaign_id], con=con)
    if c.empty:
        raise ValueError(f"unknown campaign {campaign_id}")
    camp = c.iloc[0].to_dict()
    courier = db.scalar("SELECT coalesce(max(courier_cost_uzs),0) FROM restaurants", con=con) or 0
    rows = db.df(
        """
        WITH a AS (SELECT * FROM campaign_assignments WHERE campaign_id = ?),
        o AS (
          SELECT o.guest_ref, count(*) n_orders,
                 sum(o.subtotal_uzs - o.cost_uzs - ? - o.discount_uzs) net_margin,
                 sum(o.subtotal_uzs - o.cost_uzs - ?) gross_margin,
                 sum(CASE WHEN o.campaign_id = ? THEN o.discount_uzs ELSE 0 END) camp_discount,
                 max(CASE WHEN o.campaign_id = ? THEN 1 ELSE 0 END) redeemed
          FROM orders o
          WHERE o.created_at >= ?::TIMESTAMP AND o.created_at < ?::TIMESTAMP + to_days(?)
            AND o.status = 'delivered' AND o.guest_ref IN (SELECT guest_ref FROM a)
          GROUP BY 1),
        e AS (SELECT guest_ref, sum(cost_uzs) ch_cost FROM outreach_events WHERE campaign_id = ? GROUP BY 1)
        SELECT a.guest_ref, a.variant, a.channel, a.discount_pct,
               coalesce(o.n_orders, 0) n_orders, coalesce(o.net_margin, 0) net_margin,
               coalesce(o.gross_margin, 0) gross_margin, coalesce(o.camp_discount, 0) camp_discount,
               coalesce(o.redeemed, 0) redeemed, coalesce(e.ch_cost, 0) ch_cost
        FROM a LEFT JOIN o USING (guest_ref) LEFT JOIN e USING (guest_ref)
        """,
        [campaign_id, courier, courier, campaign_id, campaign_id, camp["start_at"], camp["start_at"],
         CAMPAIGN_WINDOW_DAYS, campaign_id],
        con=con,
    )
    rows["returned"] = (rows.n_orders > 0).astype(int)
    rows["value"] = rows.net_margin - rows.ch_cost
    return rows, camp


def _boot_diff(t: np.ndarray, c: np.ndarray, n_boot: int, rng) -> tuple[float, float]:
    if len(t) == 0 or len(c) == 0:
        return (float("nan"), float("nan"))
    bt = rng.choice(t, (n_boot, len(t))).mean(axis=1) if len(t) < 20000 else np.full(n_boot, t.mean())
    bc = rng.choice(c, (n_boot, len(c))).mean(axis=1)
    d = bt - bc
    return float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))


def measure(campaign_id: str, n_boot: int = 1000, con=None, seed: int = 0) -> dict:
    rows, camp = _outcomes(campaign_id, con)
    rng = np.random.default_rng(seed)
    t = rows[rows.variant != "control"]
    c = rows[rows.variant == "control"]
    out = {
        "campaign_id": campaign_id, "name": camp["name"], "source": camp["source"],
        "start": str(camp["start_at"]), "has_control": bool(camp["has_control"]),
        "contacted": int(len(t)), "control": int(len(c)),
        "returned_contacted": int(t.returned.sum()),
        "redeemed": int(t.redeemed.sum()),
        "discount_given_uzs": int(t.camp_discount.sum()),
        "channel_cost_uzs": int(t.ch_cost.sum()),
    }
    if not camp["has_control"] or len(c) == 0:
        out.update(wasted_discount(campaign_id, rows=rows, camp=camp, con=con))
        return out
    rt, rc = t.returned.mean(), c.returned.mean()
    lo, hi = _boot_diff(t.returned.to_numpy(float), c.returned.to_numpy(float), n_boot, rng)
    # net effect = incremental orders x gross margin per order - all discounts given - channel costs.
    # Discounts and channel costs are known exactly; only incremental orders carry sampling noise.
    n = len(t)
    t_orders = t.n_orders.sum()
    gm = float(t.gross_margin.sum() / t_orders) if t_orders else 0.0
    olo, ohi = _boot_diff(t.n_orders.to_numpy(float), c.n_orders.to_numpy(float), n_boot, rng)
    d_orders = t.n_orders.mean() - c.n_orders.mean()
    fixed = float(t.camp_discount.sum() + t.ch_cost.sum())
    out.update({
        "return_rate_contacted": round(float(rt), 4), "return_rate_control": round(float(rc), 4),
        "uplift_pp": round(float(rt - rc) * 100, 2), "uplift_ci_pp": [round(lo * 100, 2), round(hi * 100, 2)],
        "incremental_returns": round(float((rt - rc) * n), 1),
        "incremental_orders": round(float(d_orders * n), 1),
        "would_have_returned_anyway": round(float(rc * n), 1),
        "gross_margin_per_order_uzs": int(gm),
        "net_effect_uzs": int(d_orders * n * gm - fixed),
        "net_effect_ci_uzs": [int(olo * n * gm - fixed), int(ohi * n * gm - fixed)],
        "by_variant": [],
    })
    for v, g in t.groupby("variant"):
        l2, h2 = _boot_diff(g.returned.to_numpy(float), c.returned.to_numpy(float), 400, rng)
        out["by_variant"].append({
            "variant": v, "n": int(len(g)), "return_rate": round(float(g.returned.mean()), 4),
            "uplift_pp": round(float(g.returned.mean() - rc) * 100, 2),
            "uplift_ci_pp": [round(l2 * 100, 2), round(h2 * 100, 2)],
            "net_per_guest_uzs": int((g.n_orders.mean() - c.n_orders.mean()) * gm
                                     - (g.camp_discount.sum() + g.ch_cost.sum()) / len(g)),
        })
    for ch, g in t.groupby("channel"):
        out.setdefault("by_channel", []).append({
            "channel": ch, "n": int(len(g)), "uplift_pp": round(float(g.returned.mean() - rc) * 100, 2),
            "net_per_guest_uzs": int((g.n_orders.mean() - c.n_orders.mean()) * gm
                                     - (g.camp_discount.sum() + g.ch_cost.sum()) / len(g))})
    return out


def wasted_discount(campaign_id: str, rows=None, camp=None, con=None) -> dict:
    """For a campaign with no control group: how many 'returned' guests would have come anyway?

    Counterfactual = the no-contact model m0 applied to each targeted guest as of the campaign start.
    """
    if rows is None:
        rows, camp = _outcomes(campaign_id, con)
    um = models.uplift_model()
    t = rows[rows.variant != "control"]
    f = guest_features(camp["start_at"], t.guest_ref.tolist(), con=con)
    base = float(um.p0(f).sum()) if um is not None and len(f) else float("nan")
    returned = int(t.returned.sum())
    anyway = min(base, returned)
    share = anyway / returned if returned else 0
    disc = int(t.camp_discount.sum())
    return {
        "claimed_returns": returned,
        "would_have_returned_anyway": round(anyway, 1),
        "truly_incremental": round(returned - anyway, 1),
        "anyway_share": round(share, 3),
        "wasted_discount_uzs": int(disc * share),
        "note": "no control group: effect estimated with the no-contact model; next time keep 10% control",
    }


def thompson_allocation(n_draws: int = 4000, seed: int = 0, con=None) -> dict:
    """Thompson sampling over discount arms (pooled randomized tests): P(arm has the best profit/guest)."""
    rows = []
    for cid in db.df("SELECT campaign_id FROM campaigns WHERE has_control", con=con).campaign_id:
        r, _ = _outcomes(cid, con)
        rows.append(r)
    if not rows:
        return {"error": "no randomized campaigns yet"}
    r = pd.concat(rows)
    aov = float(db.scalar("SELECT avg(subtotal_uzs) FROM orders WHERE status='delivered'", con=con))
    m = float(db.scalar(
        "SELECT sum(subtotal_uzs-cost_uzs-(SELECT max(courier_cost_uzs) FROM restaurants))/sum(subtotal_uzs) FROM orders",
        con=con))
    rng = np.random.default_rng(seed)
    c = r[r.variant == "control"]
    pc = rng.beta(1 + c.returned.sum(), 1 + len(c) - c.returned.sum(), n_draws)
    arms, samples = [], []
    t = r[r.variant != "control"]
    for d, g in t.groupby("discount_pct"):
        pt = rng.beta(1 + g.returned.sum(), 1 + len(g) - g.returned.sum(), n_draws)
        dd = d / 100
        profit = (pt - pc) * aov * (m - dd) - pc * aov * dd
        arms.append(int(d))
        samples.append(profit)
    S = np.vstack(samples)
    best = np.bincount(S.argmax(axis=0), minlength=len(arms)) / n_draws
    alloc = np.maximum(best, 0.10)
    alloc = alloc / alloc.sum()
    return {"arms_discount_pct": arms, "p_best": [round(float(x), 3) for x in best],
            "next_allocation": [round(float(x), 3) for x in alloc],
            "expected_profit_per_guest_uzs": [int(s.mean()) for s in S]}


def refill_earned(con=None) -> dict:
    """'Refill earned you' counter: sum of real (control-measured) net effects of Refill campaigns."""
    camps = db.df("SELECT campaign_id FROM campaigns WHERE source = 'refill' AND has_control AND status IN ('done','running')"
                  " ORDER BY start_at", con=con)
    items, total, lo, hi = [], 0, 0, 0
    for cid in camps.campaign_id:
        m = measure(cid, n_boot=500, con=con)
        items.append({"campaign_id": cid, "name": m["name"], "start": m["start"], "net_effect_uzs": m["net_effect_uzs"],
                      "ci": m["net_effect_ci_uzs"], "incremental_returns": m["incremental_returns"],
                      "discount_given_uzs": m["discount_given_uzs"], "channel_cost_uzs": m["channel_cost_uzs"]})
        total += m["net_effect_uzs"]
        lo += m["net_effect_ci_uzs"][0]
        hi += m["net_effect_ci_uzs"][1]
    return {"earned_uzs": int(total), "ci_uzs_approx": [int(lo), int(hi)],
            "incremental_returns": round(sum(i["incremental_returns"] for i in items), 1),
            "campaigns": items,
            "method": "net margin of contacted guests minus control guests, after discounts and channel costs"}
