"""`uv run refill validate`: out-of-sample check of the uplift learners on real randomized campaigns.

Per dataset: one random 70/30 split (seeded). Every learner is fit on the 70% only. On the 30% held out:
normalized Qini (with a 90% bootstrap interval), AUUC, uplift in the top 30%, uplift by decile, the cost curve,
and an off-policy replay of four policies (Refill's top-30% targeting, everyone, random 30%, nobody) in extra
conversions per 1,000 sends. The in-sample Qini on the 70% is reported too: the gap is the overfitting check
(DoorDash's S-learner: 31.8% in-sample vs 0.49% out-of-sample).

The winner is the learner with the best mean rank of held-out Qini across the datasets; ties go to the higher mean.
"""
from __future__ import annotations

import json
import time
from datetime import datetime

import numpy as np

from . import learners, metrics, public_data

ORDER = ("hillstrom", "x5", "lenta", "criteo")
TOP_K = 0.30


def evaluate_dataset(ps: public_data.PublicSet, kinds=learners.LEARNERS, seed: int = 7, test_share: float = 0.3,
                     boot: int = 100, log=print) -> dict:
    n = len(ps.y)
    rng = np.random.default_rng(seed)
    test = rng.random(n) < test_share
    Xtr, Xte = ps.X[~test].reset_index(drop=True), ps.X[test].reset_index(drop=True)
    ttr, tte, ytr, yte = ps.t[~test], ps.t[test], ps.y[~test], ps.y[test]
    e = float(ps.t.mean())
    ate = float(yte[tte == 1].mean() - yte[tte == 0].mean())
    out = {"dataset": ps.card.name, "title": ps.card.title, "source": ps.card.source, "licence": ps.card.licence,
           "treatment": ps.card.treatment, "outcome": ps.card.outcome, "note": ps.card.note, "info": ps.info,
           "rows": n, "features": int(ps.X.shape[1]), "train_rows": int((~test).sum()), "test_rows": int(test.sum()),
           "treated_share": round(e, 4), "response_rate": round(float(ps.y.mean()), 4),
           "test_ate_pp": round(100 * ate, 3), "learners": {}}
    # neutral reward model for the doubly robust replay: T-learner fit on the training part only
    rm = learners.TLearner().fit(Xtr, ttr, ytr)
    mu0, mu1 = rm.mu(Xte)
    policies = {"everyone": np.ones(len(yte)), "nobody": np.zeros(len(yte))}
    preds = {}
    fitted = {}
    for k in kinds:
        t0 = time.time()
        if k == "s_dr" and "s" in fitted and "dr" in fitted:   # same fits as the two parts, no refit
            m = learners.SDRBlend(fitted["s"], fitted["dr"])
        else:
            m = learners.make(k).fit(Xtr, ttr, ytr)
        fitted[k] = m
        u_te, u_tr = m.predict(Xte), m.predict(Xtr)
        preds[k] = u_te
        q_te = metrics.qini_auc(yte, u_te, tte)
        res = {"name": learners.NAMES[k],
               "qini_test": round(q_te, 4), "qini_test_ci90": metrics.bootstrap_qini(yte, u_te, tte, boot, seed),
               "qini_train": round(metrics.qini_auc(ytr, u_tr, ttr), 4),
               "auuc_test": round(metrics.uplift_auc(yte, u_te, tte), 4),
               "uplift_top30_pp": round(100 * metrics.uplift_at_k(yte, u_te, tte, TOP_K), 3),
               "deciles": metrics.deciles(yte, u_te, tte),
               "cost_curve": metrics.cost_curve(yte, u_te, tte, e),
               "pred_mean_pp": round(100 * float(np.mean(u_te)), 3),
               "fit_seconds": round(time.time() - t0, 1)}
        cut = np.quantile(u_te, 1 - TOP_K)
        policies[f"top30_{k}"] = (u_te >= cut).astype(float)
        out["learners"][k] = res
        log(f"  {ps.card.name:9s} {learners.NAMES[k]:17s} Qini test {q_te:+.4f} {res['qini_test_ci90']}"
            f"  train {res['qini_train']:+.4f}  top30 {res['uplift_top30_pp']:+.2f} pp  ({res['fit_seconds']} s)")
    rep = metrics.replay(yte, tte, e, policies, mu0, mu1, boot=300, seed=seed)
    # random 30%: average over draws (its expected value per send equals "everyone")
    rnd = [metrics.replay(yte, tte, e, {"r": (rng.random(len(yte)) < TOP_K).astype(float)}, mu0, mu1, boot=0)["r"]
           for _ in range(20)]
    rep["random30"] = {"sends": int(np.mean([r["sends"] for r in rnd])), "share_contacted": TOP_K,
                       "extra_per_1000_dr": round(float(np.mean([r["extra_per_1000_dr"] for r in rnd])), 2),
                       "extra_per_1000_ips": round(float(np.mean([r["extra_per_1000_ips"] for r in rnd])), 2),
                       "extra_total_dr": round(float(np.mean([r["extra_total_dr"] for r in rnd])), 1)}
    out["replay"] = rep
    return out


def choose_winner(results: list[dict], kinds=learners.LEARNERS) -> dict:
    """Best mean rank of held-out Qini across datasets; tie-break: mean Qini relative to the best learner on each
    dataset (so one dataset with large Qini values does not dominate)."""
    ranks = {k: [] for k in kinds}
    rel = {k: [] for k in kinds}
    for r in results:
        q = {k: r["learners"][k]["qini_test"] for k in kinds if k in r["learners"]}
        best = max(q.values())
        for i, k in enumerate(sorted(q, key=lambda k: -q[k])):
            ranks[k].append(i + 1)
            rel[k].append(q[k] / best if best > 0 else 0.0)
    score = {k: (float(np.mean(ranks[k])) if ranks[k] else 99.0, -float(np.mean(rel[k])) if rel[k] else 0.0)
             for k in kinds}
    winner = min(score, key=lambda k: score[k])
    lost_clearly = []
    for r in results:   # datasets where the S-learner's 90% interval lies entirely below the best learner's
        ls = r["learners"]
        b = max(ls, key=lambda k: ls[k]["qini_test"])
        if b != "s" and ls["s"]["qini_test_ci90"][1] < ls[b]["qini_test_ci90"][0]:
            lost_clearly.append({"dataset": r["dataset"], "best": b, "best_qini": ls[b]["qini_test"],
                                 "s_qini": ls["s"]["qini_test"]})
    return {"winner": winner, "mean_rank": {k: round(score[k][0], 2) for k in kinds},
            "mean_relative_qini": {k: round(-score[k][1], 3) for k in kinds},
            "s_learner_lost_clearly_on": lost_clearly}


def run(datasets=None, download: bool = False, max_mb: float = 700, x5_purchases: bool = True, log=print) -> dict:
    datasets = list(datasets or [d for d in ORDER if public_data.available().get(d) or download])
    results, skipped = [], {}
    for name in datasets:
        t0 = time.time()
        try:
            ps = public_data.load(name, download=download, max_mb=max_mb, purchases=x5_purchases)
        except Exception as e:  # noqa: BLE001  (missing file, hash mismatch, too big)
            skipped[name] = f"{type(e).__name__}: {e}"
            log(f"  {name}: skipped ({skipped[name]})")
            continue
        log(f"{ps.card.title}: {len(ps.y):,} rows, {ps.X.shape[1]} features, treated {ps.t.mean():.0%}, "
            f"response {ps.y.mean():.1%} (loaded in {time.time() - t0:.0f} s)")
        results.append(evaluate_dataset(ps, log=log))
    out = {"generated_at": datetime.now().isoformat(timespec="seconds"), "datasets": results, "skipped": skipped,
           "top_k": TOP_K, "split": "random 70/30, seed 7; all learners fit on the 70% only"}
    if results:
        out["verdict"] = choose_winner(results)
    from . import report

    report.save("public", out)
    return out


def load_results() -> dict | None:
    from . import report

    return report.load("public")
