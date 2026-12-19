"""Step 6: from interview reasons to problems a manager can tackle, ranked by so'm a month at risk.

Per reason, over the interviewed guests (one insight per guest):
- n and share, with a 90% Wilson interval;
- projected guests among ALL lapsed guests = share x N_lapsed (assumes the interviewed guests are representative);
- so'm a month at risk = sum of each interviewed guest's average monthly spend over the 3 months before their last
  order x (N_lapsed / N_answered), with a 90% bootstrap interval;
- P(#1 problem) = share of Dirichlet(1 + counts) draws in which the reason has the largest so'm at risk
  (share x mean so'm per guest of that reason), among the controllable reasons only;
- "confirmed by order data": the guest's own last 3 orders back the claim (late_delivery: a delivery took >= 60 min
  or an order was cancelled;
  wrong_or_missing_items: an order was cancelled). Shown next to the chance rate (how often a random guest's last
  3 orders would "confirm" it), so a badge is evidence, not decoration. The simulator's orders carry no item-level
  complaints, so only these two reasons can be checked.

Emerging problems: incidents dated by the guest in the latest 7 days (up to the newest dated incident) vs the 28 days
before; alert when an exact conditional Poisson test (binomial on the split) gives p < 0.05 and the recent count is
at least 3.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date, timedelta

import numpy as np
from scipy.stats import binomtest

from .lapse import LATE_MINUTES
from .reasons import CONTROLLABLE, LABEL_EN, LABEL_UZ, REASONS

Z90 = 1.6448536269514722
CHECKABLE = ("late_delivery", "wrong_or_missing_items")
SHRINK_K = 5.0          # pseudo-guests pulling a small branch/dish cell toward the overall share
MIN_CELL = 3


def wilson(k: int, n: int, z: float = Z90) -> tuple[float, float]:
    """Wilson score interval for k successes out of n (90% by default)."""
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def _reason(i: dict) -> str:
    return i.get("reason") if i.get("reason") in REASONS else "other"


def latest_per_guest(insights: list[dict]) -> list[dict]:
    """One insight per guest (the latest), so a guest called twice is counted once."""
    by: dict[str, dict] = {}
    for i in sorted(insights, key=lambda x: x.get("received_at") or ""):
        by[i["guest_ref"]] = i
    return list(by.values())


# ---------------------------------------------------------------- order data (DuckDB)

def guest_values(guest_refs: list[str], con=None) -> dict[str, float]:
    """Average monthly spend (so'm) over the 90 days up to each guest's last order. Missing guests are absent."""
    if not guest_refs:
        return {}
    from .. import db

    d = db.df(
        """WITH last AS (SELECT guest_ref, max(created_at) AS lo FROM orders
                         WHERE list_contains(?, guest_ref) GROUP BY 1)
           SELECT o.guest_ref, sum(o.subtotal_uzs) / 3.0 AS monthly
           FROM orders o JOIN last l USING (guest_ref)
           WHERE o.created_at > l.lo - INTERVAL 90 DAY GROUP BY 1""", [list(guest_refs)], con=con)
    return {r.guest_ref: float(r.monthly) for r in d.itertuples()}


def order_flags(guest_refs: list[str] | None, con=None, threshold: int | None = None) -> dict[str, dict]:
    """Per guest, over their last 3 orders: any late (>= threshold) or cancelled order, any cancelled order.
    guest_refs=None: every guest with 3+ orders (used for the chance base rate)."""
    if guest_refs is not None and not guest_refs:
        return {}
    from .. import db

    thr = threshold or LATE_MINUTES
    where, params = ("WHERE list_contains(?, guest_ref)", [list(guest_refs)]) if guest_refs is not None else ("", [])
    d = db.df(
        f"""SELECT guest_ref,
                   max(CASE WHEN coalesce(delivery_minutes, 0) >= {thr} OR cancel_reason IS NOT NULL
                            THEN 1 ELSE 0 END) AS late_or_cancel,
                   max(CASE WHEN cancel_reason IS NOT NULL THEN 1 ELSE 0 END) AS cancelled,
                   max(delivery_minutes) AS max_minutes, count(*) AS k
            FROM (SELECT guest_ref, delivery_minutes, cancel_reason,
                         row_number() OVER (PARTITION BY guest_ref ORDER BY created_at DESC) AS rn
                  FROM orders {where})
            WHERE rn <= 3 GROUP BY 1""", params, con=con)
    if guest_refs is None:
        d = d[d.k >= 3]
    return {r.guest_ref: {"late_or_cancel": bool(r.late_or_cancel), "cancelled": bool(r.cancelled),
                          "max_minutes": int(r.max_minutes) if r.max_minutes == r.max_minutes else None,
                          "threshold": thr}
            for r in d.itertuples()}


def chance_rates(con=None) -> dict:
    """How often a RANDOM guest's last 3 orders would 'confirm' each checkable claim (the bar to beat)."""
    allf = order_flags(None, con=con)
    n = len(allf) or 1
    return {"late_delivery": round(sum(f["late_or_cancel"] for f in allf.values()) / n, 3),
            "wrong_or_missing_items": round(sum(f["cancelled"] for f in allf.values()) / n, 3),
            "late_minutes": next(iter(allf.values()))["threshold"] if allf else LATE_MINUTES}


def confirmed_by_orders(insight: dict, flags: dict[str, dict]) -> bool | None:
    """True/False when the claim can be checked against the guest's own orders, None when it cannot."""
    reason = _reason(insight)
    f = flags.get(insight["guest_ref"])
    if reason not in CHECKABLE or f is None:
        return None
    return f["late_or_cancel"] if reason == "late_delivery" else f["cancelled"]


# ---------------------------------------------------------------- ranking

def rank(insights: list[dict], n_lapsed: int | None, values: dict[str, float] | None = None,
         flags: dict[str, dict] | None = None, chance: dict | None = None, *, draws: int = 2000,
         seed: int = 0) -> dict:
    """Problems to tackle, ranked by so'm a month at risk. Deterministic for a given input (fixed seed)."""
    ins = latest_per_guest(insights)
    n = len(ins)
    values = values or {}
    flags = flags or {}
    if n == 0:
        return {"answered": 0, "n_lapsed": n_lapsed, "rows": [], "context": [], "values_known": 0}
    reasons = [_reason(i) for i in ins]
    known = [values[i["guest_ref"]] for i in ins if i["guest_ref"] in values]
    fill = float(np.median(known)) if known else 0.0
    vals = np.array([values.get(i["guest_ref"], fill) for i in ins], dtype=float)
    scale = (n_lapsed / n) if n_lapsed and n_lapsed >= n else 1.0
    counts = Counter(reasons)
    rng = np.random.default_rng(seed)

    # bootstrap the so'm at risk per reason: resample interviewed guests with replacement
    idx = rng.integers(0, n, size=(draws, n))
    codes = np.array([REASONS.index(r) for r in reasons])
    boot_codes, boot_vals = codes[idx], vals[idx]

    # P(#1): Dirichlet over all reasons, so'm = share x mean so'm per guest of the reason x N_lapsed
    alpha = np.array([1 + counts[r] for r in REASONS], dtype=float)
    shares = rng.dirichlet(alpha, size=draws)
    mean_val = np.array([vals[codes == k].mean() if counts[r] else (vals.mean() if n else 0.0)
                         for k, r in enumerate(REASONS)])
    ctrl = [REASONS.index(r) for r in CONTROLLABLE]
    som_draws = shares[:, ctrl] * mean_val[ctrl]
    winner = np.argmax(som_draws, axis=1)
    p_first = {CONTROLLABLE[j]: float((winner == j).mean()) for j in range(len(ctrl))}

    with_kw = [i for i in ins if i.get("keyword_reason")]
    agreement = (sum(i["keyword_reason"] == _reason(i) for i in with_kw) / len(with_kw)) if with_kw else None

    rows, context = [], []
    for k, r in enumerate(REASONS):
        c = counts[r]
        if not c:
            continue
        items = [i for i in ins if _reason(i) == r]
        lo, hi = wilson(c, n)
        som = float(vals[codes == k].sum() * scale)
        boot = (np.where(boot_codes == k, boot_vals, 0.0).sum(axis=1)) * scale
        conf = [confirmed_by_orders(i, flags) for i in items]
        checkable = [x for x in conf if x is not None]
        quotes = [i for i in sorted(items, key=lambda i: (i.get("origin") != "live", i.get("needs_check") is True,
                                                           -len(i.get("quote") or ""))) if i.get("quote")][:2]
        row = {
            "reason": r, "label_uz": LABEL_UZ[r], "label_en": LABEL_EN[r], "count": c,
            "share": round(c / n, 4), "share_ci90": [round(lo, 4), round(hi, 4)],
            "projected_guests": round(c / n * n_lapsed) if n_lapsed else None,
            "projected_ci90": [round(lo * n_lapsed), round(hi * n_lapsed)] if n_lapsed else None,
            "som_month": int(round(som, -3)),
            "som_month_ci90": [int(round(float(np.percentile(boot, 5)), -3)),
                               int(round(float(np.percentile(boot, 95)), -3))],
            "som_per_guest_month": int(round(float(vals[codes == k].mean()), -2)),
            "p_first": round(p_first.get(r, 0.0), 3) if r in CONTROLLABLE else None,
            "confirmed": sum(bool(x) for x in checkable) if r in CHECKABLE else None,
            "checkable": len(checkable) if r in CHECKABLE else None,
            "chance_rate": (chance or {}).get(r) if r in CHECKABLE else None,
            "needs_check": sum(bool(i.get("needs_check")) or i.get("quote_verified") is False for i in items),
            "wants_callback": sum(bool(i.get("wants_callback")) for i in items),
            "live": sum(i.get("origin") == "live" for i in items),
            "quotes": [{"text": q["quote"], "needs_check": bool(q.get("needs_check")) or q.get("quote_verified") is False,
                        "origin": q.get("origin")} for q in quotes],
        }
        (rows if r in CONTROLLABLE else context).append(row)
    rows.sort(key=lambda x: (-x["som_month"], -x["count"]))
    for j, row in enumerate(rows, 1):
        row["rank"] = j
    return {"answered": n, "n_lapsed": n_lapsed, "scale": round(scale, 3), "values_known": len(known),
            "values_imputed": n - len(known), "agreement": round(agreement, 3) if agreement is not None else None,
            "agreement_n": len(with_kw), "rows": rows, "context": context,
            "p_first": {r: round(v, 3) for r, v in p_first.items()},
            "late_minutes": (chance or {}).get("late_minutes"),
            "som_month_total": int(round(sum(x["som_month"] for x in rows), -3))}


def breakdown(insights: list[dict], key: str, k: float = SHRINK_K, min_cell: int = MIN_CELL) -> list[dict]:
    """Reasons per branch/dish. Only cells with >= min_cell guests; shares shrunk toward the overall share."""
    ins = latest_per_guest(insights)
    n = len(ins)
    if not n:
        return []
    overall = Counter(_reason(i) for i in ins)
    acc: dict[str, Counter] = defaultdict(Counter)
    for i in ins:
        v = (i.get("details") or {}).get(key)
        if v:
            acc[str(v)][_reason(i)] += 1
    rows = []
    for name, c in acc.items():
        total = sum(c.values())
        if total < min_cell:
            continue
        shrunk = {r: (c[r] + k * overall[r] / n) / (total + k) for r in REASONS}
        top = sorted((r for r in c), key=lambda r: -shrunk[r])[:3]
        rows.append({"name": name, "total": total,
                     "reasons": [{"reason": r, "label_uz": LABEL_UZ[r], "count": c[r],
                                  "share_shrunk": round(shrunk[r], 3),
                                  "vs_overall": round(shrunk[r] - overall[r] / n, 3)} for r in top]})
    return sorted(rows, key=lambda x: -x["total"])


# ---------------------------------------------------------------- emerging problems

def incident_date(i: dict) -> date | None:
    """The date the guest named for the incident (YYYY-MM-DD, or mid-month for YYYY-MM). Undated insights are
    left out of the trend: the arrival time of a batch of calls says nothing about when problems happened."""
    d = str((i.get("details") or {}).get("approx_date") or "")
    try:
        if len(d) >= 10:
            return date.fromisoformat(d[:10])
        if len(d) == 7:
            return date.fromisoformat(d + "-15")
    except ValueError:
        return None
    return None


def emerging(insights: list[dict], ref: date | None = None, recent_days: int = 7, base_days: int = 28,
             min_n: int = 3, alpha: float = 0.05) -> dict:
    """Reasons whose incidents in the latest `recent_days` jumped vs the `base_days` before them."""
    ins = latest_per_guest(insights)
    dated = [(incident_date(i), _reason(i)) for i in ins]
    dated = [(d, r) for d, r in dated if d is not None]
    undated = len(ins) - len(dated)
    if not dated:
        return {"ref": None, "alerts": [], "rows": [], "dated": 0, "undated": undated}
    ref = ref or min(max(d for d, _ in dated), date.today())
    start_recent = ref - timedelta(days=recent_days - 1)
    start_base = start_recent - timedelta(days=base_days)
    rows = []
    for r in REASONS:
        a = sum(1 for d, x in dated if x == r and start_recent <= d <= ref)
        b = sum(1 for d, x in dated if x == r and start_base <= d < start_recent)
        if a + b == 0:
            continue
        p = binomtest(a, a + b, recent_days / (recent_days + base_days), alternative="greater").pvalue
        ratio = (a / recent_days) / ((b + 0.5) / base_days)
        rows.append({"reason": r, "label_uz": LABEL_UZ[r], "recent": a, "base": b, "rate_ratio": round(ratio, 2),
                     "p_value": round(float(p), 4), "alert": bool(a >= min_n and p < alpha)})
    rows.sort(key=lambda x: x["p_value"])
    return {"ref": ref.isoformat(), "recent_from": start_recent.isoformat(), "base_from": start_base.isoformat(),
            "alerts": [x for x in rows if x["alert"]], "rows": rows, "dated": len(dated), "undated": undated}


def seed_spike(reason: str = "late_delivery", n: int = 5, run_id: str | None = None, branch: str | None = None,
               dish: str | None = None) -> list[str]:
    """Demo only: add `n` simulated insights of one reason dated in the latest week of the run, so the emerging
    alert can be shown. Uses lapsed guests of the run who were not interviewed; marked source "sim_spike"."""
    from . import store

    run = store.latest_run()
    if run is None:
        raise RuntimeError("no win-back run yet: run `uv run qayt winback` first")
    run_id = run_id or run["run_id"]
    ins = store.insights(run_id, include_live=True)
    have = {i["guest_ref"] for i in ins}
    ref = date.fromisoformat(emerging(ins)["ref"] or date.today().isoformat())  # the same window the report uses
    pool = [g for g in store.run_guests(run_id) if g["guest_ref"] not in have]
    pool.sort(key=lambda g: g["guest_ref"])
    ids = []
    for j, g in enumerate(pool[:n]):
        d = ref - timedelta(days=j % 5)
        insight = {"reason": reason,
                   "details": {"dish": dish or g.get("fav_dish"), "branch": branch or g.get("home_branch"),
                               "approx_date": d.isoformat(), "note": "simulated spike (demo)"},
                   "sentiment": "negative", "summary": f"{LABEL_UZ[reason]} (simulyatsiya: sun'iy portlash, demo)",
                   "quote": "", "wants_callback": False, "language": g.get("language"), "source": "sim_spike",
                   "model": None, "confidence": 0.5}
        ids.append(store.add_insight(insight, guest_ref=g["guest_ref"], origin="funnel", run_id=run_id,
                                     request_id=f"spike-{run_id}-{reason}-{j}", campaign_id=run["campaign_id"],
                                     true_reason=reason))
    return ids


# ---------------------------------------------------------------- weekly theme pass over "other" (optional, Claude)

THEMES_SYSTEM = ("You group short notes from guests of one restaurant (Tashkent) who stopped ordering and whose reason "
                 "did not fit a fixed list. Return JSON only: {\"themes\": [{\"theme_uz\": short Uzbek Latin name, "
                 "\"count\": n, \"refs\": [guest_ref, ...]}]}, at most 5 themes, every note in exactly one theme, "
                 "a theme only if the notes say it. Never invent facts, names or numbers.")


def themes(insights: list[dict], agent=None) -> dict:
    """Group the `other` notes into themes with Claude (Opus 5.5 via the agent harness, server-side fallbacks).
    Optional: without credentials it is skipped with a note; nothing else depends on it."""
    import json

    notes = [{"ref": i["guest_ref"], "note": (i.get("details") or {}).get("note") or i.get("summary") or ""}
             for i in latest_per_guest(insights) if _reason(i) == "other"]
    notes = [n for n in notes if n["note"]]
    if len(notes) < 2:
        return {"skipped": True, "note": "fewer than 2 'other' notes", "themes": []}
    from ..agent import harness
    from . import store

    try:
        agent = agent or harness.Agent(effort="low")
        resp = agent._create([{"role": "user", "content": json.dumps(
            [{"ref": n["ref"], "note": store.scrub(n["note"])[:300]} for n in notes], ensure_ascii=False)}],
            None, THEMES_SYSTEM, "low", max_tokens=4000)
    except harness.AgentUnavailable as e:
        return {"skipped": True, "note": str(e), "themes": []}
    text = harness._text(resp.content)
    try:
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return {"skipped": True, "note": "Claude did not return JSON", "themes": []}
    known = {n["ref"] for n in notes}
    out = []
    for t in data.get("themes", [])[:5]:
        refs = [r for r in t.get("refs", []) if r in known]
        if refs:
            out.append({"theme_uz": str(t.get("theme_uz", ""))[:60], "count": len(refs), "refs": refs})
    return {"skipped": False, "model": getattr(agent, "model", None), "notes": len(notes),
            "themes": sorted(out, key=lambda x: -x["count"])}
