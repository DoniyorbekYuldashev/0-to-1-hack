"""Personal offers within a budget, with the chance each one works and what the whole plan should pay back.

How a guest's offer is chosen (all numbers per guest, next 7 days):
  p0     chance the guest orders anyway: a model trained on this restaurant's own history and checked on the
         last week it did not see (backtest AUC is reported);
  uplift extra chance the offer adds: a prior from public randomized tests (X5 SMS, Hillstrom) scaled by what this
         guest's history says (discount hunter, full-price regular, drifting...). It is a prior: the local control
         group replaces it with the measured effect after the first campaign;
  value  uplift x margin of their usual order
         - discount paid to everyone who redeems, including those who would have ordered anyway (p0)
         + commission saved when a would-be aggregator order moves to the restaurant's own channel
         - message cost.
The plan takes the best offer per guest, keeps those that pay, and fills the budget by value per so'm.
A Monte Carlo over the uplift uncertainty gives the payoff range and the chance the plan pays off.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from ..config import VAR_DIR, env
from . import patterns as P
from . import outreach as O
from . import routines as R

LEVELS = (0.0, 0.10, 0.15, 0.20)
GOALS = ("best", "routine", "winback", "frequency", "quiet_hours", "direct")


def assumptions(d: dict | None = None, **over) -> dict:
    meta = (d or {}).get("meta", {})
    a = {
        "food_cost_ratio": float(meta.get("food_cost_ratio") or env("REFILL_FOOD_COST_RATIO", "0.35")),
        "aggregator_commission": float(env("REFILL_AGGREGATOR_COMMISSION", "0.20")),
        "shift_rate": 0.25,          # share of would-be aggregator orders that move to the own channel for a perk
        "redeem_rate": 0.90,         # share of offer holders who use it when they order
        "lift": {0.0: 0.010, 0.10: 0.025, 0.15: 0.035, 0.20: 0.045},  # +pp in 7-day order chance (public tests)
        "lift_sigma": 0.6,           # uncertainty of the prior (lognormal): wide on purpose
        "quiet_window_factor": 0.7,  # an offer valid only 15-18h converts less
        "routine_factor": 1.2,       # a guest who still orders and lost one habit responds more than a lapsed one
        "occasion_window_factor": 0.85,  # an offer valid only at that occasion (e.g. weekday lunch) converts less
        "habit_return_base": 0.15,   # chance a guest goes back to a dropped habit in 7 days unprompted (prior)
        "global_holdout": 0.05,      # Mindbox-style: 5% never get anything, the long-run yardstick
        "send_cost": {"telegram": 0, "app": 0},
        "fatigue_cost": 300,         # so'm per message: unsubscribes and attention are not free (frequency cap)
        "horizon_days": 7,
    }
    for k, v in over.items():
        if v is not None:
            a[k] = v
    return a


def _hash01(s: str) -> float:
    return int(hashlib.sha256(s.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


# ---------------------------------------------------------------- base chance model (trained on own history)

def _features(o: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    h = o[o["created_at"] < cutoff].sort_values("created_at")
    if h.empty:
        return pd.DataFrame()
    h = h.assign(is_agg=(h["channel"] == "aggregator").astype(float), disc=h["has_discount"].astype(float),
                 gap=h.groupby("guest_ref")["created_at"].diff().dt.total_seconds() / 86400)
    g = h.groupby("guest_ref").agg(n=("order_id", "size"), last=("created_at", "max"), first=("created_at", "min"),
                                   avg_check=("total_uzs", "mean"), agg_share=("is_agg", "mean"),
                                   disc_share=("disc", "mean"), gap=("gap", "median"))
    gap = g["gap"]
    rec = (cutoff - g["last"]).dt.total_seconds() / 86400
    ten = (cutoff - g["first"]).dt.total_seconds() / 86400
    gap = gap.fillna(ten.clip(lower=7)).clip(lower=0.5)
    return pd.DataFrame({"log_n": np.log1p(g["n"]), "log_rec": np.log1p(rec), "log_gap": np.log1p(gap),
                         "late": np.clip(rec / gap, 0, 10), "log_check": np.log(g["avg_check"].clip(lower=1000)),
                         "agg_share": g["agg_share"], "disc_share": g["disc_share"].astype(float),
                         "single": (g["n"] == 1).astype(float)})


def _labels(o: pd.DataFrame, cutoff: pd.Timestamp, horizon: int) -> set:
    w = o[(o["created_at"] >= cutoff) & (o["created_at"] < cutoff + timedelta(days=horizon))]
    return set(w["guest_ref"])


def base_model(d: dict, horizon: int = 7) -> dict:
    """Logistic model of 'orders in the next 7 days', trained on earlier weeks, tested on the latest week."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, roc_auc_score

    if "base_model" in d:
        return d["base_model"]
    o = P._done(d["orders"])
    o = o[~o["guest_pseudo"] & o["guest_ref"].notna()]
    asof = pd.Timestamp(d["asof"])
    first = o["created_at"].min()

    def xy(cut):
        X = _features(o, cut)
        y = X.index.isin(_labels(o, cut, horizon)).astype(int)
        return X, y

    test_cut = asof - timedelta(days=horizon)
    train_cuts = [c for c in (test_cut - timedelta(days=7), test_cut - timedelta(days=14)) if c - first >= timedelta(days=7)]
    out: dict = {"horizon_days": horizon, "kind": "heuristic"}
    if train_cuts:
        parts = [xy(c) for c in train_cuts]
        X = pd.concat([p[0] for p in parts])
        y = np.concatenate([p[1] for p in parts])
        Xt, yt = xy(test_cut)
        if len(set(y)) == 2 and len(set(yt)) == 2:
            m = LogisticRegression(max_iter=500).fit(X, y)
            pt = m.predict_proba(Xt)[:, 1]
            top = np.argsort(-pt)[: max(1, len(pt) // 5)]
            out = {"kind": "logistic", "horizon_days": horizon, "test_week_start": str(test_cut.date()),
                   "auc": round(float(roc_auc_score(yt, pt)), 3), "brier": round(float(brier_score_loss(yt, pt)), 3),
                   "predicted_rate": round(float(pt.mean()), 3), "actual_rate": round(float(yt.mean()), 3),
                   "top20_capture": round(float(yt[top].sum() / max(1, yt.sum())), 3),
                   "train_rows": int(len(X)), "test_rows": int(len(Xt))}
            Xa, ya = xy(test_cut)
            m = LogisticRegression(max_iter=500).fit(pd.concat([X, Xa]), np.concatenate([y, ya]))
            out["_model"] = m
    d["base_model"] = out
    return out


def p0_now(d: dict) -> pd.Series:
    o = P._done(d["orders"])
    o = o[~o["guest_pseudo"] & o["guest_ref"].notna()]
    asof = pd.Timestamp(d["asof"]) + timedelta(seconds=1)
    X = _features(o, asof)
    bm = base_model(d)
    if bm.get("_model") is not None:
        return pd.Series(bm["_model"].predict_proba(X)[:, 1], index=X.index)
    gap = np.expm1(X["log_gap"])
    return pd.Series(1 - np.exp(-7 / gap) * np.exp(-0.15 * np.clip(X["late"] - 1.5, 0, None)), index=X.index)


# ---------------------------------------------------------------- offer value per guest

def _candidates(d: dict, a: dict, goal: str) -> pd.DataFrame:
    g = P.guest_profiles(d).copy()
    g["p0"] = g["guest_ref"].map(p0_now(d)).fillna(0.05).clip(0.001, 0.98)
    g["global_holdout"] = g["guest_ref"].map(lambda r: _hash01(r + ":global") < a["global_holdout"])
    reach = g["reach"].notna() & ~g["global_holdout"]
    quiet = {w["branch_id"]: w for w in P.quiet_windows(d)}
    stop = d["stoplist"]
    stopped = set(zip(stop.get("branch_id", []), stop.get("product_id", []))) if len(stop) else set()
    qr = R.quiet_routines(d).set_index("guest_ref") if goal in ("best", "routine") else pd.DataFrame()
    rows = []
    fc, com = a["food_cost_ratio"], a["aggregator_commission"]
    for r in g[reach].itertuples(index=False):
        prod, price = r.fav_product, r.fav_price
        if (r.home_branch, r.fav_product_id) in stopped or not isinstance(prod, str):
            prod, price = getattr(r, "fav_product_2"), getattr(r, "fav_price_2")
        if not isinstance(prod, str) or not price or price != price:
            prod, price = None, r.avg_check * 0.5
        goals = []
        if r.segment in ("drifting", "lapsed", "one_time"):
            goals.append("winback")
        if r.segment in ("regular", "new"):
            goals.append("frequency")
        if r.home_branch in quiet:
            goals.append("quiet_hours")
        if r.mixed_channel:
            goals.append("direct")
        rt = qr.loc[r.guest_ref] if r.guest_ref in qr.index else None
        if rt is not None and rt["kind"] == "dish" and (r.home_branch, rt["place"]) in stopped:
            rt = None  # never advertise a dish that cannot be cooked at their branch today
        if rt is not None:
            goals.append("routine")
        if goal != "best":
            goals = [x for x in goals if x == goal]
        seg_m = {"drifting": 1.3, "lapsed": 0.7, "regular": 1.0, "new": 0.9, "one_time": 0.6}.get(r.segment, 1.0)
        margin = r.avg_check * (1 - fc)
        p0_own, p0_agg = r.p0 * r.own_share, r.p0 * r.agg_share
        best = None
        for gl in goals:
            g_prod, g_price, g_margin, g_p0own, g_p0agg, g_seg = prod, price, margin, p0_own, p0_agg, seg_m
            factor = a["quiet_window_factor"] if gl == "quiet_hours" else 1.0
            shift = a["shift_rate"] if gl == "direct" else 0.0
            if gl == "routine":
                # the offer only works inside the dropped habit (lunch-only code, that dish, own channel), so the
                # orders that would happen anyway are the habit coming back by itself, not the guest's other orders
                g_seg, hb = a["routine_factor"], a["habit_return_base"]
                g_p0own = r.p0 * hb
                if rt["kind"] == "dish":
                    g_prod, g_price = rt["label"], rt["value_per_visit"]
                    g_margin = rt["value_per_visit"] * (1 - fc)
                elif rt["kind"] == "occasion":
                    g_margin = rt["value_per_visit"] * (1 - fc)
                    factor = a["occasion_window_factor"]
                elif rt["kind"] == "channel":
                    shift, g_p0agg = a["shift_rate"], r.p0 * (1 - hb)
            for lv in LEVELS:
                sens = g_seg * ((1.6 if r.discount_hunter else 0.4 if r.full_price else 1.0) if lv > 0 else 1.0)
                lift = a["lift"][lv] * sens * factor
                u = min(lift, 0.5 * (1 - r.p0))
                disc = lv * g_price
                redeem = a["redeem_rate"] * (g_p0own + u + g_p0agg * shift)
                spend = redeem * disc + a["send_cost"].get(r.reach, 0)
                gain = u * g_margin + g_p0agg * shift * com * r.avg_check - spend - a["fatigue_cost"]
                if best is None or gain > best["exp_gain"]:
                    best = {"goal": gl, "level": lv, "uplift": u, "exp_spend": spend, "exp_gain": gain, "shift": shift,
                            "disc_value": disc, "product": g_prod, "product_price": g_price, "margin": g_margin,
                            "p0_own": g_p0own, "p0_agg": g_p0agg,
                            "p0_target": g_p0own if gl == "routine" else r.p0}
        if best is None:
            continue
        win = quiet.get(r.home_branch) if best["goal"] == "quiet_hours" else None
        is_rt = best["goal"] == "routine"
        rows.append({"guest_ref": r.guest_ref, "segment": r.segment, "reach": r.reach, "home_branch": r.home_branch,
                     "avg_check": r.avg_check, "p0": r.p0, "n_orders": r.n, "gap_d": r.gap_d,
                     "routine_kind": rt["kind"] if is_rt else None, "routine_place": rt["place"] if is_rt else None,
                     "routine_label": rt["label"] if is_rt else None,
                     "routine_every_d": float(rt["gap_d"]) if is_rt else None,
                     "routine_last_d": float(rt["recency_d"]) if is_rt else None,
                     "recency_d": r.recency_d, "fav_hour": r.fav_hour, "discount_hunter": r.discount_hunter,
                     "full_price": r.full_price, "window": f"{win['start']:02d}-{win['end']:02d}" if win else None,
                     **best})
    return pd.DataFrame(rows)


def _why(r) -> str:
    bits = []
    k = r.get("routine_kind") if r["goal"] == "routine" else None
    if k == "occasion":
        bits.append(f"ordered at {r['routine_label']} every {r['routine_every_d']:.0f}d, none for "
                    f"{r['routine_last_d']:.0f}d, still orders at other times")
    elif k == "dish":
        bits.append(f"put {r['routine_label']} in most orders, stopped {r['routine_last_d']:.0f}d ago, still orders")
    elif k == "channel":
        bits.append(f"ordered in your own bot/app every {r['routine_every_d']:.0f}d, last {r['routine_last_d']:.0f}d ago; "
                    f"now orders via aggregators")
    elif k == "restaurant":
        bits.append(f"ordered at {r['routine_label']} every {r['routine_every_d']:.0f}d, now {r['routine_last_d']:.0f}d")
    elif r["segment"] == "drifting":
        bits.append(f"usually orders every {r['gap_d']:.0f}d, now {r['recency_d']:.0f}d since last")
    elif r["segment"] == "lapsed":
        bits.append(f"silent {r['recency_d']:.0f}d")
    elif r["segment"] == "regular":
        bits.append(f"regular ({int(r['n_orders'])} orders)")
    if r["full_price"] and r["level"] == 0:
        bits.append("never uses discounts: reminder only")
    if r["discount_hunter"]:
        bits.append("responds to discounts")
    if r["goal"] == "direct" and not k:
        bits.append(f"{r['p0_agg'] / max(r['p0'], 1e-9):.0%} of orders via aggregators")
    if r["goal"] == "quiet_hours" and r["window"]:
        bits.append(f"valid {r['window']}h at home branch")
    return "; ".join(bits)


# ---------------------------------------------------------------- the plan

def _simulate(t: pd.DataFrame, a: dict, sims: int = 4000, seed: int = 7) -> dict:
    rng = np.random.default_rng(seed)
    sig = a["lift_sigma"]
    m = rng.lognormal(-sig * sig / 2, sig, sims)
    mean_s = a["shift_rate"]
    s = rng.beta(2.5, 2.5 * (1 - mean_s) / mean_s, sims) if mean_s > 0 else np.zeros(sims)
    u, p0o, p0a = t["uplift"].to_numpy(), t["p0_own"].to_numpy(), t["p0_agg"].to_numpy()
    direct = (t["shift"] > 0).to_numpy().astype(float)
    disc, mar, chk = t["disc_value"].to_numpy(), t["margin"].to_numpy(), t["avg_check"].to_numpy()
    send = t["reach"].map(a["send_cost"]).fillna(0).to_numpy() + a["fatigue_cost"]
    r, com = a["redeem_rate"], a["aggregator_commission"]
    U = np.minimum(np.outer(m, u), 1 - (p0o + p0a))                   # sims x guests
    extra = U.sum(1)
    shift = np.outer(s, p0a * direct)
    redeem = r * (p0o + U + shift)
    spend = (redeem * disc).sum(1) + send.sum()
    gain = (U * mar).sum(1) + (shift * com * chk).sum(1) - spend
    sd = np.sqrt((U * (1 - U) * mar ** 2).sum(1) + (redeem * (1 - redeem) * disc ** 2).sum(1))
    gain = gain + rng.standard_normal(sims) * sd
    extra = extra + rng.standard_normal(sims) * np.sqrt((U * (1 - U)).sum(1))
    # break-even: the share of the prior uplift the real effect must reach
    a_lin = float((u * mar).sum() - (r * u * disc).sum())
    b_lin = float((mean_s * p0a * direct * com * chk).sum() - (r * (p0o + mean_s * p0a * direct) * disc).sum() - send.sum())
    be = (-b_lin / a_lin) if a_lin > 0 else None
    q = lambda x, p: float(np.percentile(x, p))  # noqa: E731
    return {"net_expected": round(float(gain.mean()), -3), "net_p10": round(q(gain, 10), -3), "net_p90": round(q(gain, 90), -3),
            "chance_pays_off": round(float((gain > 0).mean()), 3), "extra_orders": round(float(extra.mean()), 1),
            "extra_orders_p10": round(q(extra, 10), 1), "extra_orders_p90": round(q(extra, 90), 1),
            "spend_expected": round(float(spend.mean()), -3),
            "break_even_share_of_prior": round(be, 2) if be is not None and be > 0 else (0.0 if be is not None else None),
            "break_even_text": ("pays off even with zero uplift (commission saved on orders moved to own channel)"
                                if be is not None and be <= 0 else
                                f"pays off if the real effect reaches {be:.0%} of the public-test effect" if be is not None
                                else "does not pay off at any uplift")}


def plan(budget: int = 2_000_000, goal: str = "best", commission: float | None = None, max_level: float = 0.20,
         d: dict | None = None, save: bool = True) -> dict:
    d = d or P.load()
    from . import scenarios as S

    if goal in S.GOALS:   # the seven network scenarios: same budget, controls, codes and texts, per scenario
        return S.plan(budget=budget, goal=goal, d=d, save=save, max_level=max_level, commission=commission)
    if goal not in GOALS:
        raise ValueError(f"goal must be one of {GOALS + S.GOALS}")
    a = assumptions(d, aggregator_commission=commission)
    c = _candidates(d, a, goal)
    c = c[c["level"] <= max_level + 1e-9] if len(c) else c
    if c.empty:
        return {"error": "no reachable guests for this goal", "assumptions": _public_a(a)}
    pos = c[c["exp_gain"] > 0].copy()
    pos["ratio"] = pos["exp_gain"] / pos["exp_spend"].clip(lower=1.0)
    pos = pos.sort_values(["ratio", "exp_gain"], ascending=False)
    pos = pos[pos["exp_spend"].cumsum() <= budget]
    now = datetime.now()
    plan_id = "dlv_" + now.strftime("%Y%m%d_%H%M%S")
    n = len(pos)
    ctrl_share = 0.5 if n < 400 else 0.10
    pos["control"] = pos["guest_ref"].map(lambda r: _hash01(r + ":" + plan_id) < ctrl_share)
    treat = pos[~pos["control"]]
    sim = _simulate(treat, a) if len(treat) else {}
    # the naive alternative: 15% off to every reachable guest, same prior, same model
    naive = c.copy()
    naive["level"], naive["shift"] = 0.15, 0.0
    sens = np.where(naive["discount_hunter"], 1.6, np.where(naive["full_price"], 0.4, 1.0))
    seg = naive["segment"].map({"drifting": 1.3, "lapsed": 0.7, "regular": 1.0, "new": 0.9, "one_time": 0.6}).fillna(1)
    naive["uplift"] = np.minimum(a["lift"][0.15] * sens * seg, 0.5 * (1 - naive["p0"]))
    naive["disc_value"] = 0.15 * naive["product_price"]
    naive_sim = _simulate(naive, a, sims=2000)
    bm = {k: v for k, v in base_model(d).items() if not k.startswith("_")}
    treat = treat.assign(routine_kind=treat["routine_kind"].fillna(""))
    by_goal = (treat.groupby(["goal", "routine_kind", "level"]).agg(guests=("guest_ref", "size"), exp_gain=("exp_gain", "sum"),
                                                    exp_spend=("exp_spend", "sum"), avg_p0=("p0_target", "mean"),
                                                    avg_uplift=("uplift", "mean")).reset_index())
    top = treat.sort_values("exp_gain", ascending=False).head(25).copy()
    top["why"] = top.apply(_why, axis=1)
    cols = ["guest_ref", "segment", "goal", "routine_kind", "routine_place", "routine_label", "level", "product",
            "window", "reach", "fav_hour", "p0", "uplift", "exp_gain", "exp_spend", "why"]
    top = top.assign(p0=top["p0_target"])  # shown as "chance anyway": for a habit offer, the habit coming back alone
    top_rows = O.decorate(_round_records(top[cols]), plan_id, d["meta"].get("restaurant") or "", now)
    out = {
        "plan_id": plan_id, "created_at": now.isoformat(timespec="seconds"), "as_of": str(d["asof"]),
        "restaurant": d["meta"].get("restaurant"), "fixture": bool(d["meta"].get("fixture")),
        "budget": int(budget), "goal": goal, "guests_considered": int(len(c)),
        "selected": int(n), "treated": int(len(treat)), "local_control": int(pos["control"].sum()),
        "local_control_share": ctrl_share,
        "global_holdout_excluded": int(P.guest_profiles(d)["guest_ref"].map(lambda r: _hash01(r + ":global") < a["global_holdout"]).sum()),
        "forecast": sim, "vs_send_everyone_15pct": {"guests": int(len(naive)), **naive_sim},
        "by_offer": _round_records(by_goal), "top_offers": top_rows,
        "routines": R.summary(d),
        "base_model": bm, "assumptions": _public_a(a),
        "measurement": f"{int(pos['control'].sum())} selected guests get nothing (local control) and "
                       f"{a['global_holdout']:.0%} of all guests are held out for good: extra orders = treated minus control.",
    }
    if save:
        pdir = VAR_DIR / "delever_plans"
        pdir.mkdir(parents=True, exist_ok=True)
        pos_out = pos[["guest_ref", "goal", "routine_kind", "routine_place", "routine_label", "level", "product",
                       "window", "reach", "fav_hour", "control", "p0", "uplift", "exp_gain"]]
        (pdir / f"{plan_id}.json").write_text(json.dumps({**out, "assignments": _round_records(pos_out)},
                                                         ensure_ascii=False, default=str), encoding="utf-8")
    return out


def explain_guest(guest_ref: str, d: dict | None = None) -> dict:
    d = d or P.load()
    g = P.guest_profiles(d)
    row = g[g["guest_ref"] == guest_ref]
    if row.empty:
        return {"error": "unknown guest_ref (or a shared aggregator account)"}
    a = assumptions(d)
    r = _round_records(row)[0]
    p0 = float(p0_now(d).get(guest_ref, 0.05))
    c = _candidates(d, a, "best")
    chosen = c[c["guest_ref"] == guest_ref]
    prof = {k: r.get(k) for k in ("segment", "n", "gap_d", "recency_d", "avg_check", "agg_share", "disc_share",
                                  "fav_product", "fav_hour", "reach", "discount_hunter", "full_price")}
    return {"guest_ref": guest_ref, "profile": prof, "p0_next_7d": round(p0, 3),
            "offer": _round_records(chosen.assign(why=chosen.apply(_why, axis=1)))[0] if len(chosen) else None,
            "note": "no own-channel contact (aggregator-only or held out): Refill does not contact this guest"
                    if chosen.empty else None}


def _public_a(a: dict) -> dict:
    return {**a, "lift": {f"{int(k * 100)}%": v for k, v in a["lift"].items()},
            "_source": "lift prior from public randomized tests (X5 RetailHero SMS, Hillstrom e-mail); "
                       "aggregator_commission is an assumption: set your contract rate"}


def _clean(v):
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        v = float(v)
        if v != v:
            return None
        return round(v, 3) if abs(v) < 10 else round(v)
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    return v


def _round_records(df: pd.DataFrame) -> list[dict]:
    return [{k: _clean(v) for k, v in rec.items()} for rec in df.to_dict("records")]
