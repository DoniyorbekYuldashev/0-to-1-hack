"""Policy replay with a held-out check on the simulator, next to the simulator's hidden truth (research #1).

Time split: models are trained on the September randomized test only and judged on the November test (9,000
guests, 20% control, discount 0/10/15/20% and channel drawn at random). Nothing from November is used to fit.

1. Ranking check: held-out Qini of S/T/X/DR (offer vs control), and how well each recovers the TRUE uplift
   (Spearman, true uplift captured by the top 30%).
2. Policy replay on the November log: Refill's per-guest rule (planner formula with the S-learner), the same with
   the T-learner, Refill restricted to SMS, Refill + rhythm gate, an assumed Delever-style trigger (silent >= 30 days
   -> the same 15% SMS code), blanket 15% SMS, random 30% SMS, nobody. Each policy's extra returns are estimated
   off-policy (IPS, SNIPS, doubly robust with a 90% bootstrap interval) from the logged random assignment with its
   exact propensities, and shown next to the truth (the simulator's true uplift of the chosen offers).
3. Rhythm-gate check: true uplift per gate state, and whether gating raises true extra returns per send.

Truth: `sim_truth_assign` (hidden inputs of `true_uplift` at send time, written by the simulator). Delivery
failures (3%) are inside both the log and the truth (intention to treat).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import db
from ..analytics import rhythm_gate, uplift
from ..analytics.guests import FEATURES
from ..config import CHANNELS, DISCOUNT_LEVELS, ChannelPrices
from ..data.simulator import true_uplift
from . import learners, metrics

TRAIN = ("c_test_sep",)
TEST = "c_test_nov"
CONTROL_P = 0.20
DELIVERED = 0.97
ACTIONS = [(d, c) for c in CHANNELS for d in DISCOUNT_LEVELS]


def channel_probs(g: pd.DataFrame) -> pd.DataFrame:
    """P(channel | guest) of the simulator's random test (see data/simulator.py, kind='random')."""
    base = {"push": g.consent_push.astype(bool), "telegram": g.consent_telegram.astype(bool),
            "sms": (g.consent_sms & ~g.opted_out_sms).astype(bool)}
    k = sum(v.astype(int) for v in base.values()).to_numpy()
    call = g.consent_call.astype(bool).to_numpy()
    out = {}
    with np.errstate(divide="ignore", invalid="ignore"):
        for ch, has in base.items():
            h = has.to_numpy()
            p = np.where(call, 0.35 / (k + 1) + 0.65 / np.where(k > 0, k, 1), 1.0 / np.where(k > 0, k, 1))
            out[ch] = np.where(h, p, 0.0)
        out["call"] = np.where(call, np.where(k > 0, 0.35 / (k + 1), 0.35), 0.0)
    # no base channel but call consent: 65% of the time the list is empty and the simulator falls back to push
    out["push"] = np.where((k == 0) & call, 0.65, out["push"])
    return pd.DataFrame(out, index=g.index)


def _profit(u, p0, aov, margin, d, cost):
    return u * aov * (margin - d / 100) - p0 * aov * d / 100 - cost


def run(con=None, boot: int = 300, seed: int = 7, log=print) -> dict:
    if not db.scalar("SELECT count(*) FROM information_schema.tables WHERE table_name = 'sim_truth_assign'", con=con):
        return {"error": "no sim_truth_assign table: re-run `uv run refill simulate` (or `refill validate --sim` "
                         "builds its own simulator database)"}
    rows = uplift.training_rows(con)
    tr = rows[rows.campaign_id.isin(TRAIN)].reset_index(drop=True)
    te = rows[rows.campaign_id == TEST].reset_index(drop=True)
    truth = db.df("SELECT * FROM sim_truth_assign WHERE campaign_id = ?", [TEST], con=con)
    prof = db.df("SELECT guest_ref, consent_push, consent_telegram, consent_sms, consent_call, opted_out_sms "
                 "FROM guests", con=con)
    truth = truth.drop(columns="campaign_id").rename(columns={"recency_days": "recency_days_true",
        "price_sensitivity": "price_sensitivity_true", "churned": "churned_true"})
    te = te.merge(truth, on="guest_ref", how="left").merge(prof, on="guest_ref", how="left")
    floor = float(db.scalar("SELECT margin_floor_pct FROM restaurants LIMIT 1", con=con) or 0.30)
    prices = ChannelPrices()
    n = len(te)
    y = te["y"].to_numpy(float)
    treated = te["treated"].to_numpy(bool)
    pc = channel_probs(te)
    # true uplift of every action for every test guest (ITT: x 0.97 delivered)
    U = {}
    for d, c in ACTIONS:
        u = true_uplift(te.recency_days_true, te.price_sensitivity_true, te.churned_true.astype(bool), d, c)
        U[(d, c)] = DELIVERED * np.minimum(u, 1 - te.p0_true.to_numpy())
    p0_true = te.p0_true.to_numpy()
    # logging propensity of each action and the logged action
    def prop(d, c):
        return (1 - CONTROL_P) * (1 / len(DISCOUNT_LEVELS)) * pc[c].to_numpy()
    logged_d = te["discount_pct"].to_numpy(int)
    logged_c = te["channel"].astype(str).to_numpy()

    log(f"Simulator replay: train on {', '.join(TRAIN)} ({len(tr):,} rows), test on {TEST} ({n:,} guests)")
    # ---- production models trained on the older campaign only
    models = {"s": uplift.train(con, "s", rows=tr), "t": uplift.train(con, "t", rows=tr)}
    pred = {}
    for k, m in models.items():
        p0 = m.p0(te)
        pred[k] = {"p0": p0, "u": {(d, c): m.uplift(te, d, c, p0=p0) for d, c in ACTIONS}}

    # ---- 1. ranking check (offer vs control) against truth
    u_log_true = sum(0.25 * pc[c].to_numpy() * U[(d, c)] for d, c in ACTIONS)
    rank = {}
    for k in ("s", "t"):
        u_hat = sum(0.25 * pc[c].to_numpy() * pred[k]["u"][(d, c)] for d, c in ACTIONS)
        rank[f"prod_{k}"] = _rank_stats(y, u_hat, treated, u_log_true, f"Refill production {k.upper()}-learner "
                                                                         "(discount x channel)")
    Xtr, Xte = tr[FEATURES].astype(float), te[FEATURES].astype(float)
    for k in learners.LEARNERS:
        m = learners.make(k).fit(Xtr, tr["treated"].to_numpy(int), tr["y"].to_numpy(int))
        rank[k] = _rank_stats(y, m.predict(Xte), treated, u_log_true, learners.NAMES[k] + " (offer vs control)")
    for k, r in rank.items():
        log(f"  {r['name']:42s} Qini {r['qini_test']:+.4f}  Spearman vs truth {r['spearman_vs_truth']:+.3f}  "
            f"top30 true uplift {r['top30_true_pp']:.2f} pp (all {r['all_true_pp']:.2f})")

    # ---- 2. policies
    sms_ok = (te.consent_sms & ~te.opted_out_sms).to_numpy(bool)
    ch_ok = {"push": te.consent_push.to_numpy(bool), "telegram": te.consent_telegram.to_numpy(bool),
             "sms": sms_ok, "call": te.consent_call.to_numpy(bool)}
    aov = te["aov"].to_numpy(float)
    margin = te["basket_margin"].to_numpy(float)
    start = pd.Timestamp(db.scalar("SELECT start_at FROM campaigns WHERE campaign_id = ?", [TEST], con=con))
    gate = rhythm_gate.states(start, te.guest_ref.tolist(), con=con)
    state = te[["guest_ref"]].merge(gate[["guest_ref", "state"]], on="guest_ref", how="left")["state"] \
        .fillna("likely_gone").to_numpy()

    def best(k, channels):
        best_p = np.full(n, 0.0)
        act = np.full(n, -1)
        for i, (d, c) in enumerate(ACTIONS):
            if c not in channels:
                continue
            ok = ch_ok[c] & (margin - d / 100 >= floor)
            p = _profit(pred[k]["u"][(d, c)], pred[k]["p0"], aov, margin, d, prices.cost(c))
            better = ok & (p > best_p)
            best_p = np.where(better, p, best_p)
            act = np.where(better, i, act)
        return act

    fixed = ACTIONS.index((15, "sms"))
    rng = np.random.default_rng(seed)
    rec_start = te["recency_days"].to_numpy(float)
    pol = {
        "refill": best("s", CHANNELS),
        "refill_t_learner": best("t", CHANNELS),
        "refill_sms_only": best("s", ("sms",)),
        "refill_plus_rhythm_gate": np.where(state == "overdue", best("s", CHANNELS), -1),
        "delever_trigger_30d_sms15": np.where(sms_ok & (rec_start >= 30), fixed, -1),
        "blanket_sms15": np.where(sms_ok, fixed, -1),
        "random30_sms15": np.where(sms_ok & (rng.random(n) < 0.30), fixed, -1),
        "nobody": np.full(n, -1),
    }
    labels = {"refill": "Refill (S-learner, planner rule)", "refill_t_learner": "Refill rule with T-learner",
              "refill_sms_only": "Refill targeting, SMS only", "refill_plus_rhythm_gate": "Refill + rhythm gate",
              "delever_trigger_30d_sms15": "Trigger: silent >= 30 d -> 15% SMS (assumed)",
              "blanket_sms15": "Everyone: 15% SMS", "random30_sms15": "Random 30%: 15% SMS", "nobody": "No offer"}
    # per-row logged action index (-1 = control)
    act_index = {a: i for i, a in enumerate(ACTIONS)}
    logged = np.array([-1 if not t else act_index.get((int(d), str(c)), -2)
                       for t, d, c in zip(treated, logged_d, logged_c)])
    q0 = pred["s"]["p0"]
    idx = rng.integers(0, n, (boot, n))
    policies = {}
    for name, a in pol.items():
        contact = a >= 0
        u_true = np.zeros(n)
        q_hat = np.zeros(n)
        p_log = np.ones(n)
        cost = np.zeros(n)
        disc = np.zeros(n)
        for i, (d, c) in enumerate(ACTIONS):
            m = a == i
            if m.any():
                u_true[m] = U[(d, c)][m]
                q_hat[m] = pred["s"]["u"][(d, c)][m]
                p_log[m] = prop(d, c)[m]
                cost[m] = prices.cost(c)
                disc[m] = d
        match = contact & (logged == a)
        ctrl = logged == -1
        ips = np.where(contact, match / p_log * y - ctrl / CONTROL_P * y, 0.0)
        dr = np.where(contact, q_hat + match / p_log * (y - (q0 + q_hat)) - ctrl / CONTROL_P * (y - q0), 0.0)
        w = np.where(contact, match / p_log, ctrl / CONTROL_P)
        w0 = ctrl / CONTROL_P
        snips = n * ((w * y).sum() / max(w.sum(), 1e-9) - (w0 * y).sum() / w0.sum())
        sends = int(contact.sum())
        bs = dr[idx].sum(axis=1)
        lo, hi = np.percentile(bs, [5, 95])
        profit_true = float(np.where(contact, _profit(u_true, p0_true, aov, margin, disc, cost), 0).sum())
        per = 1000 / sends if sends else 0.0
        policies[name] = {
            "label": labels[name], "sends": sends, "contact_cost_uzs": int(cost.sum()),
            "extra_true": round(float(u_true.sum()), 1),
            "extra_dr": round(float(dr.sum()), 1), "extra_dr_ci90": [round(float(lo), 1), round(float(hi), 1)],
            "extra_ips": round(float(ips.sum()), 1), "extra_snips": round(float(snips), 1),
            "extra_per_1000_true": round(float(u_true.sum()) * per, 1),
            "extra_per_1000_dr": round(float(dr.sum()) * per, 1),
            "truth_inside_ci90": bool(lo <= u_true.sum() <= hi) if sends else True,
            "profit_true_uzs": int(round(profit_true)),
            "matched_log_rows": int(match.sum()),
        }
        log(f"  {labels[name]:44s} sends {sends:5d}  extra: truth {u_true.sum():6.1f}  DR {dr.sum():6.1f} "
            f"[{lo:6.1f}, {hi:6.1f}]  per 1000: truth {u_true.sum() * per:5.1f} DR {dr.sum() * per:5.1f}")

    # ---- 3. rhythm gate: true uplift (15% SMS) by state
    u15 = U[(15, "sms")]
    gate_tab = []
    for s_ in ("on_rhythm", "overdue", "likely_gone"):
        m = state == s_
        gate_tab.append({"state": s_, "guests": int(m.sum()),
                         "true_uplift_sms15_pp": round(100 * float(u15[m].mean()), 2) if m.any() else None,
                         "p0_true": round(float(p0_true[m].mean()), 3) if m.any() else None})
    # CUPAC: out-of-sample R^2 of the no-offer prediction on November's control group
    c = ~treated
    r = float(np.corrcoef(q0[c], y[c])[0, 1]) if c.sum() > 10 else 0.0
    out = {"train": list(TRAIN), "test": TEST, "test_guests": n, "ranking": rank, "policies": policies,
           "rhythm_gate": gate_tab, "cupac_r2_out_of_sample": round(r * r, 4),
           "notes": ["The Delever trigger is an assumed setup (silent 30 days -> the same 15% SMS code); "
                     "confirm Delever's real default.",
                     "Profit uses the planner formula with the simulator's true uplift and true no-offer chance.",
                     "Refill's rule here has no budget cap (the live planner adds one)."]}
    g = {p["state"]: p for p in gate_tab}
    log(f"  rhythm gate true uplift (15% SMS): " + ", ".join(f"{k} {v['true_uplift_sms15_pp']} pp ({v['guests']})"
                                                            for k, v in g.items()))
    return out


def _rank_stats(y, u_hat, t, u_true, name) -> dict:
    from scipy.stats import spearmanr

    k = max(1, int(0.3 * len(u_hat)))
    top = np.argsort(-u_hat)[:k]
    return {"name": name, "qini_test": round(metrics.qini_auc(y, u_hat, t.astype(float)), 4),
            "spearman_vs_truth": round(float(spearmanr(u_hat, u_true).statistic), 3),
            "top30_true_pp": round(100 * float(u_true[top].mean()), 3),
            "all_true_pp": round(100 * float(u_true.mean()), 3)}


def build_sim_db(seed: int = 7, log=print) -> str:
    """A separate simulator database for the replay (never touches var/refill.duckdb)."""
    from ..config import VAR_DIR
    from ..data.simulator import run as simulate

    path = VAR_DIR / "validation" / f"sim_seed{seed}.duckdb"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        log(f"building a separate simulator database {path.name} (seed {seed}) ...")
        simulate(seed=seed, path=path)
    return str(path)
