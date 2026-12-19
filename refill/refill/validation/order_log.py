"""Lapse detection and forecasting checked on an order log's own future (works on any canonical database:
a BYOD import, Delever, or the simulator).

Lapse backtest: at a cutoff 30 days before the end, score every guest with 4+ order days and 14-180 days of
silence by (a) the own-rhythm overdue ratio (`winback.lapse.rhythm`) and (b) plain days silent (a fixed
"silent N days" trigger). Outcome: did the guest order in the next 30 days? A good lapse signal ranks the guests
who do NOT come back first: we report the ROC AUC for "no return" and the return rate of the flagged guests when
both rules flag the same number of guests.

Forecast backtest: `analytics.forecast.train` already holds out the last 28 days; here it is compared with the
seasonal-naive forecast (same weekday last week), daily WAPE.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import db


def lapse_backtest(con=None, horizon_days: int = 30, overdue_x: float = 3.0) -> dict:
    from sklearn.metrics import roc_auc_score

    from ..winback.lapse import rhythm

    end = pd.Timestamp(db.scalar("SELECT max(created_at) FROM orders", con=con)).normalize()
    cutoff = end - pd.Timedelta(days=horizon_days)
    r = rhythm(cutoff, con=con)
    pool = r[(r.n_orders >= 4) & (r.recency_days >= 14) & (r.recency_days <= 180)].copy()
    if len(pool) < 100:
        return {"error": f"only {len(pool)} guests with 4+ order days silent 14-180 days at the cutoff"}
    back = db.df("SELECT DISTINCT guest_ref FROM orders WHERE created_at >= ?::TIMESTAMP AND created_at < "
                 "?::TIMESTAMP", [cutoff, cutoff + pd.Timedelta(days=horizon_days)], con=con)
    pool["returned"] = pool.guest_ref.isin(set(back.guest_ref)).astype(int)
    gone = 1 - pool["returned"]
    flagged_own = pool.overdue >= overdue_x
    k = int(flagged_own.sum())
    top_fixed = pool.recency_days.rank(method="first", ascending=False) <= k
    fixed30 = pool.recency_days >= 30
    return {
        "cutoff": str(cutoff.date()), "horizon_days": horizon_days, "guests_scored": int(len(pool)),
        "base_return_rate": round(float(pool.returned.mean()), 4),
        "auc_no_return": {"own_rhythm_overdue": round(float(roc_auc_score(gone, pool.overdue)), 4),
                          "days_silent": round(float(roc_auc_score(gone, pool.recency_days)), 4)},
        "flagged_same_count": {"guests": k,
                               "own_rhythm_return_rate": round(float(pool.returned[flagged_own].mean()), 4),
                               "days_silent_return_rate": round(float(pool.returned[top_fixed].mean()), 4)},
        "fixed_30_days": {"guests": int(fixed30.sum()), "return_rate": round(float(pool.returned[fixed30].mean()), 4)},
        "own_rhythm_3x": {"guests": k, "return_rate": round(float(pool.returned[flagged_own].mean()), 4)},
    }


def forecast_backtest(con=None, days: int = 28) -> dict:
    from ..analytics import forecast

    fm = forecast.train(con, backtest_days=days)
    hist = forecast.hourly_demand(con)
    d = hist.assign(day=hist.ts.dt.normalize()).groupby(["branch_id", "day"])["orders"].sum().reset_index()
    last = d.day.max()
    test = d[d.day > last - pd.Timedelta(days=days)].copy()
    prev = d.assign(day=d.day + pd.Timedelta(days=7)).rename(columns={"orders": "naive"})
    test = test.merge(prev, on=["branch_id", "day"], how="left").dropna()
    naive = float(np.abs(test.orders - test.naive).sum() / max(test.orders.sum(), 1))
    model = {k: round(v, 4) for k, v in fm.wape.items() if k.endswith("_daily")}
    return {"days": days, "daily_wape_model": model,
            "daily_wape_model_mean": round(float(np.mean(list(model.values()))), 4) if model else None,
            "daily_wape_naive_same_weekday": round(naive, 4),
            "hourly_wape_model": round(float(fm.wape.get("all_hourly", float("nan"))), 4)}


def run(con=None, label: str = "") -> dict:
    src = db.scalar("SELECT any_value(source) FROM restaurants", con=con)
    out = {"source": src, "label": label or src, "lapse": lapse_backtest(con), "forecast": forecast_backtest(con)}
    o = db.df("SELECT count(*) n, count(DISTINCT guest_ref) g, min(created_at) a, max(created_at) b FROM orders",
              con=con).iloc[0]
    out["orders"] = {"rows": int(o.n), "guests": int(o.g), "from": str(o.a)[:10], "to": str(o.b)[:10]}
    return out
