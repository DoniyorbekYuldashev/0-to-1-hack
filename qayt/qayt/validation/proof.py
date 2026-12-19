"""The venue's "Can we prove it at your size?" card: power.card() with this venue's own numbers.

Defaults come from the latest win-back run (guests in wave 1, its control share and control return rate); without
a run, the lapsed guests reachable by SMS and an 8% base rate. CUPAC's R^2 is measured out of sample: a no-offer
model fit on older campaigns' control groups, scored on the most recent campaign's control group.
"""
from __future__ import annotations

import threading

import numpy as np

from .. import db
from ..analytics import power
from ..analytics.guests import FEATURES

_cache: dict = {}
_lock = threading.Lock()


def cupac_r2(con=None) -> dict:
    from ..analytics import models, uplift
    from ..analytics.uplift import _clf

    sig = models.data_signature(con)
    with _lock:
        if sig in _cache:
            return _cache[sig]
    camps = db.df("SELECT campaign_id FROM campaigns WHERE has_control AND status IN ('done','running') "
                  "ORDER BY start_at", con=con)["campaign_id"].tolist()
    out = {"r2": 0.0, "basis": "fewer than two campaigns with a control group: no CUPAC claim"}
    if len(camps) >= 2:
        rows = uplift.training_rows(con)
        c = rows[~rows["treated"]]
        old, new = c[c.campaign_id.isin(camps[:-1])], c[c.campaign_id == camps[-1]]
        if len(old) >= 200 and len(new) >= 50 and new["y"].nunique() > 1:
            m = _clf(300, 7, 100).fit(old[FEATURES], old["y"])
            p = m.predict_proba(new[FEATURES])[:, 1]
            r = float(np.corrcoef(p, new["y"])[0, 1])
            out = {"r2": round(max(0.0, r) ** 2, 4),
                   "basis": f"no-offer model fit on {len(old):,} control guests of older campaigns, scored on "
                            f"{len(new):,} control guests of {camps[-1]} (out of sample)"}
    with _lock:
        _cache[sig] = out
    return out


def _defaults(con=None) -> dict:
    d = {"guests": None, "base_rate": None, "control_share": None, "last_run": None}
    try:
        from ..winback import store

        run = store.latest_run()
    except Exception:  # noqa: BLE001
        run = None
    if run:
        res = (run.get("summary") or {}).get("wave1", {}).get("results", {}).get("all") or {}
        n = int(res.get("treated", 0)) + int(res.get("control", 0))
        if n:
            d.update(guests=n, base_rate=float(res.get("control_rate") or 0.08),
                     control_share=float((run.get("params") or {}).get("control_share") or 0.2),
                     last_run={"run_id": run["run_id"], "guests": n, "lift_pp": res.get("lift_pp"),
                               "ci90_pp": res.get("ci90_pp"), "control_rate": res.get("control_rate")})
    if d["guests"] is None:
        from ..analytics import models
        from ..winback.lapse import find_lapsed

        lap = find_lapsed(models.today(con), con=con)
        d["guests"] = int((lap.consent_sms & ~lap.opted_out_sms).sum()) if len(lap) else 0
    return d


def venue_card(guests: int | None = None, control_share: float | None = None, base_rate: float | None = None,
               con=None) -> dict:
    d = _defaults(con)
    n = int(guests or d["guests"] or 0)
    if n < 20:
        return {"error": "not enough guests for a test with a control group"}
    p0 = float(base_rate if base_rate is not None else (d["base_rate"] or 0.08))
    cs = control_share if control_share is not None else d["control_share"]
    cu = cupac_r2(con)
    c = power.card(n, p0, cs, cupac_r2=cu["r2"])
    src = db.scalar("SELECT any_value(source) FROM restaurants", con=con) or "simulator"
    c["venue"] = {"source": src, "simulated_venue": src == "simulator",
                  "guests_basis": "latest win-back run (wave 1: SMS + control)" if guests is None and d["last_run"]
                  else ("given" if guests else "lapsed guests reachable by SMS")}
    c["cupac"] = cu
    c["last_run"] = d["last_run"]
    c["reference_2000_guests_8pct"] = {"control_10": round(power.mde_pp(2000, 0.10, 0.08), 2),
                                       "control_20": round(power.mde_pp(2000, 0.20, 0.08), 2)}
    c["plain_uz"] = power.plain_uz(c)
    c["labels"] = ["network prior: SIMULATED venues until Delever shares real campaign results"] + \
                  (["venue: simulated demo restaurant"] if src == "simulator" else [])
    return c
