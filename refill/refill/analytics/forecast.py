"""Hourly demand forecast per branch (LightGBM, Poisson) with calendar + weekly-lag features.

Direct model: every lag is >= 7 days, so one model forecasts up to 7 days ahead with no recursion.
Works the same on simulator or Delever data (only needs orders with branch_id and created_at).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

import lightgbm as lgb
import numpy as np
import pandas as pd

from .. import db
from .calendar import calendar_features

HORIZON_DAYS = 7
LAGS_H = (168, 336, 504, 672)


def hourly_demand(con=None) -> pd.DataFrame:
    """Full hourly grid per branch (closed hours = 0): placed orders (all statuses) and delivered."""
    raw = db.df(
        """
        SELECT branch_id, date_trunc('hour', created_at) AS ts, count(*) AS orders,
               sum(CASE WHEN status = 'delivered' THEN 1 ELSE 0 END) AS delivered,
               sum(CASE WHEN cancel_reason = 'overload' THEN 1 ELSE 0 END) AS lost
        FROM orders GROUP BY 1, 2
        """,
        con=con,
    )
    if raw.empty:
        return raw
    start = raw["ts"].min().normalize()
    end = raw["ts"].max().normalize() + timedelta(hours=23)
    grid = pd.MultiIndex.from_product(
        [sorted(raw["branch_id"].unique()), pd.date_range(start, end, freq="h")], names=["branch_id", "ts"])
    out = raw.set_index(["branch_id", "ts"]).reindex(grid, fill_value=0).reset_index()
    return out


def _features(frame: pd.DataFrame, branches: list[str]) -> pd.DataFrame:
    cal = calendar_features(frame["ts"])
    X = cal.copy()
    X["branch"] = pd.Categorical(frame["branch_id"].to_numpy(), categories=branches).codes
    for lag in LAGS_H:
        X[f"lag_{lag}"] = frame[f"lag_{lag}"].to_numpy()
    X["lag_mean4"] = frame[[f"lag_{l}" for l in LAGS_H]].mean(axis=1).to_numpy()
    X["level_7d"] = frame["level_7d"].to_numpy()
    return X


def _add_lags(series: pd.DataFrame) -> pd.DataFrame:
    """series: one branch, continuous hourly index, column 'orders'."""
    s = series.copy()
    for lag in LAGS_H:
        s[f"lag_{lag}"] = s["orders"].shift(lag)
    s["level_7d"] = s["orders"].rolling(168, min_periods=24).mean().shift(168)
    return s


@dataclass
class ForecastModel:
    model: lgb.LGBMRegressor
    branches: list[str]
    dispersion: float
    wape: dict
    trained_until: pd.Timestamp
    open_hours: dict

    def predict(self, hist: pd.DataFrame, start: date, days: int = 2) -> pd.DataFrame:
        days = min(days, HORIZON_DAYS)
        rows = []
        for b in self.branches:
            h = hist[hist.branch_id == b][["ts", "orders"]].set_index("ts").sort_index()
            fut_idx = pd.date_range(pd.Timestamp(start), periods=24 * days, freq="h")
            full = pd.concat([h, pd.DataFrame(index=fut_idx[~fut_idx.isin(h.index)], data={"orders": np.nan})])
            full = full.sort_index()
            full = full.asfreq("h")
            lagged = _add_lags(full.rename_axis("ts").reset_index().assign(branch_id=b))
            lagged = lagged[lagged.ts.isin(fut_idx)]
            rows.append(lagged)
        fut = pd.concat(rows, ignore_index=True)
        X = _features(fut, self.branches)
        mu = np.clip(self.model.predict(X), 0, None)
        oh = fut["branch_id"].map(lambda b: self.open_hours.get(b, (9, 24)))
        is_open = [(o[0] <= t.hour < o[1]) for o, t in zip(oh, fut["ts"])]
        mu = np.where(is_open, mu, 0.0)
        sd = np.sqrt(self.dispersion * mu)
        return pd.DataFrame({
            "branch_id": fut["branch_id"].to_numpy(), "ts": fut["ts"].to_numpy(), "forecast": mu,
            "lo": np.clip(mu - 1.28 * sd, 0, None), "hi": mu + 1.28 * sd, "open": is_open,
        })


def _training_frame(hist: pd.DataFrame, branches: list[str]) -> pd.DataFrame:
    parts = []
    for b in branches:
        s = hist[hist.branch_id == b].sort_values("ts").reset_index(drop=True)
        parts.append(_add_lags(s))
    fr = pd.concat(parts, ignore_index=True)
    return fr.dropna(subset=[f"lag_{LAGS_H[-1]}", "level_7d"])


def _open_hours(con=None) -> dict:
    try:
        b = db.df("SELECT branch_id, open_hour, close_hour FROM branches", con=con)
        return {r.branch_id: (int(r.open_hour), int(r.close_hour)) for r in b.itertuples()}
    except Exception:
        return {}


def _fit(fr: pd.DataFrame, branches: list[str]) -> lgb.LGBMRegressor:
    X = _features(fr, branches)
    m = lgb.LGBMRegressor(objective="poisson", n_estimators=500, learning_rate=0.04, num_leaves=31,
                          min_child_samples=20, subsample=0.9, subsample_freq=1, colsample_bytree=0.9,
                          verbose=-1, n_jobs=4)
    m.fit(X, fr["orders"].to_numpy(), categorical_feature=["branch"])
    return m


def train(con=None, backtest_days: int = 28) -> ForecastModel:
    hist = hourly_demand(con)
    branches = sorted(hist["branch_id"].unique())
    fr = _training_frame(hist, branches)
    open_hours = _open_hours(con)
    if fr.empty:
        raise RuntimeError("not enough history to train the hourly forecast (needs more than 7 days of orders)")
    # short real histories (e.g. a 35-day Delever sync): back-test on the last third instead of 28 days
    span = (fr["ts"].max() - fr["ts"].min()).days
    backtest_days = max(3, min(backtest_days, span // 3))
    cutoff = fr["ts"].max() - pd.Timedelta(days=backtest_days)
    tr, te = fr[fr.ts <= cutoff], fr[fr.ts > cutoff]
    m_bt = _fit(tr, branches)
    pred = np.clip(m_bt.predict(_features(te, branches)), 0, None)
    te = te.assign(pred=pred)
    wape = {}
    for b in branches:
        t = te[te.branch_id == b]
        wape[b] = float(np.abs(t.orders - t.pred).sum() / max(t.orders.sum(), 1))
        daily = t.groupby(t.ts.dt.date)[["orders", "pred"]].sum()
        wape[f"{b}_daily"] = float(np.abs(daily.orders - daily.pred).sum() / max(daily.orders.sum(), 1))
    tot = float(np.abs(te.orders - te.pred).sum() / max(te.orders.sum(), 1))
    wape["all_hourly"] = tot
    mask = te.pred > 0.5
    disp = float(np.mean((te.orders[mask] - te.pred[mask]) ** 2 / te.pred[mask])) if mask.any() else 1.0
    model = _fit(fr, branches)
    return ForecastModel(model=model, branches=branches, dispersion=max(disp, 1.0), wape=wape,
                         trained_until=hist["ts"].max(), open_hours=open_hours)
