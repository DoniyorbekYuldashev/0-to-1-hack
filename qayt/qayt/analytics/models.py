"""Train, cache and evaluate the models (forecast + uplift). Pure analytics, no LLM."""
from __future__ import annotations

import pickle
import threading
import time
from datetime import datetime

import numpy as np
import pandas as pd

from .. import db
from ..config import CHANNELS, DISCOUNT_LEVELS, VAR_DIR
from . import forecast, uplift
from .guests import guest_features

_cache: dict = {}
_lock = threading.Lock()
def _model_file():
    from ..config import source

    return VAR_DIR / f"models_{source()}.pkl"


def data_signature(con=None) -> str:
    r = db.df("SELECT count(*) n, max(created_at) mx FROM orders", con=con)
    nc = db.scalar("SELECT count(*) FROM campaign_assignments", con=con)
    return f"{int(r.n[0])}|{r.mx[0]}|{nc}"


def today(con=None) -> datetime:
    """The 'current day' for planning: the day after the last order in the data (real data: now)."""
    mx = db.scalar("SELECT max(created_at) FROM orders", con=con)
    src = db.scalar("SELECT any_value(source) FROM restaurants", con=con)
    if src and src != "simulator":
        return pd.Timestamp.now(tz="Asia/Tashkent").tz_localize(None).normalize().to_pydatetime()
    return (pd.Timestamp(mx).normalize() + pd.Timedelta(days=1)).to_pydatetime()


def train_all(force: bool = False, con=None) -> dict:
    sig = data_signature(con)
    if not force and _model_file().exists():
        try:
            with open(_model_file(), "rb") as fh:
                saved = pickle.load(fh)
            if saved.get("signature") == sig:
                with _lock:
                    _cache.update(saved)
                return {"cached": True, "signature": sig}
        except Exception:
            pass
    t0 = time.time()
    fm = forecast.train(con)
    t1 = time.time()
    um = uplift.train(con)
    t2 = time.time()
    saved = {"signature": sig, "forecast": fm, "uplift": um, "trained_at": datetime.now().isoformat()}
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    with open(_model_file(), "wb") as fh:
        pickle.dump(saved, fh)
    with _lock:
        _cache.clear()
        _cache.update(saved)
    print(f"trained forecast in {t1 - t0:.1f}s (WAPE daily ~{np.mean([v for k, v in fm.wape.items() if k.endswith('_daily')]):.1%}),"
          f" uplift in {t2 - t1:.1f}s ({'ok' if um else 'no randomized campaigns yet'})")
    return {"cached": False, "signature": sig, "forecast_wape": fm.wape,
            "uplift_rows": None if um is None else {"control": um.n_control, "treated": um.n_treated}}


def get(name: str):
    with _lock:
        if name in _cache:
            return _cache[name]
    train_all()
    with _lock:
        return _cache.get(name)


def forecast_model() -> forecast.ForecastModel:
    return get("forecast")


def uplift_model() -> uplift.UpliftModel | None:
    """Uplift model of this data source; on real data with no randomized campaign yet, the simulator-trained
    model is used as a prior (flagged `prior=True`) until Refill's first test with a control group comes back."""
    um = get("uplift")
    if um is not None:
        return um
    with _lock:
        if "uplift_prior" in _cache:
            return _cache["uplift_prior"]
    prior = None
    f = VAR_DIR / "models_simulator.pkl"
    if f.exists():
        try:
            with open(f, "rb") as fh:
                prior = pickle.load(fh).get("uplift")
            if prior is not None:
                prior.prior = True
        except Exception:
            prior = None
    with _lock:
        _cache["uplift_prior"] = prior
    return prior


def evaluate(con=None) -> dict:
    """Compare model uplift with the simulator's hidden truth (simulator data only)."""
    if not db.scalar("SELECT count(*) FROM sim_truth_uplift", con=con):
        return {"error": "no simulator truth in this database"}
    um = uplift_model()
    as_of = pd.Timestamp(db.scalar("SELECT max(as_of) FROM sim_truth_uplift", con=con))
    truth = db.df("SELECT * FROM sim_truth_uplift WHERE as_of = ?", [as_of.date()], con=con)
    f = guest_features(as_of, con=con)
    f = f[(f.recency_days >= 7) & (f.recency_days <= 240)].reset_index(drop=True)
    p0 = um.p0(f)
    t0 = truth[(truth.channel == "push") & (truth.discount_pct == 0)].set_index("guest_ref")["p0_true"]
    out = {"n_guests": int(len(f)),
           "p0_mae": round(float(np.abs(p0 - t0.reindex(f.guest_ref).to_numpy()).mean()), 4)}
    res = []
    for ch in CHANNELS:
        for d in DISCOUNT_LEVELS:
            u = um.uplift(f, d, ch, p0=p0)
            t = truth[(truth.channel == ch) & (truth.discount_pct == d)].set_index("guest_ref")["uplift_true"]
            tt = t.reindex(f.guest_ref).to_numpy()
            corr = float(pd.Series(u).corr(pd.Series(tt), method="spearman"))
            res.append({"channel": ch, "discount": d, "pred_mean": round(float(u.mean()), 4),
                        "true_mean": round(float(tt.mean()), 4), "spearman": round(corr, 3),
                        "mae": round(float(np.abs(u - tt).mean()), 4)})
    out["actions"] = res
    # targeting quality: true uplift captured by top-20% of predicted (sms 15%)
    u = um.uplift(f, 15, "sms", p0=p0)
    tt = truth[(truth.channel == "sms") & (truth.discount_pct == 15)].set_index("guest_ref")["uplift_true"]
    tt = tt.reindex(f.guest_ref).to_numpy()
    k = int(0.2 * len(f))
    top = np.argsort(-u)[:k]
    out["top20_true_uplift"] = round(float(tt[top].mean()), 4)
    out["random_true_uplift"] = round(float(tt.mean()), 4)
    out["targeting_lift"] = round(float(tt[top].mean() / max(tt.mean(), 1e-9)), 2)
    # by recency bucket
    bins = [7, 14, 30, 60, 90, 150, 240]
    f["bucket"] = pd.cut(f.recency_days, bins)
    f["u_pred"] = u
    f["u_true"] = tt
    out["by_recency_sms15"] = [
        {"recency": str(b), "pred": round(float(g.u_pred.mean()), 4), "true": round(float(g.u_true.mean()), 4),
         "n": int(len(g))}
        for b, g in f.groupby("bucket", observed=True)]
    return out
