"""Out-of-sample uplift metrics for one binary treatment on randomized data.

- `qini_auc`: normalized Qini coefficient, the same definition as scikit-uplift's `qini_auc_score`
  (negative_effect=True): area between the model's Qini curve and the random line, divided by that of the perfect
  ranking. 0 = random ranking, 1 = perfect; it is small on real data (perfect = every treated responder first).
- `uplift_auc`: the same normalization on the uplift curve (scikit-uplift `uplift_auc_score`).
- `uplift_at_k`: observed treated minus control response rate in the top k% by predicted uplift.
- `deciles`: observed vs predicted uplift per decile of predicted uplift.
- `cost_curve`: extra conversions (IPW) against sends when the top k% are contacted. Cost per send is fixed
  (one SMS), so cost is proportional to sends; AUCC 0.5 = random targeting, 1 = all extra conversions first.
- `replay`: off-policy value (IPS, SNIPS, DR) of policies, in extra conversions per 1,000 sends vs no offer,
  with bootstrap CIs. Propensities are the known randomization shares.
"""
from __future__ import annotations

import numpy as np


def _auc(x, y) -> float:
    return float(np.trapezoid(y, x)) if hasattr(np, "trapezoid") else float(np.trapz(y, x))


def qini_curve(y, uplift, t):
    y, uplift, t = np.asarray(y, float), np.asarray(uplift, float), np.asarray(t, float)
    order = np.argsort(uplift, kind="mergesort")[::-1]
    y, uplift, t = y[order], uplift[order], t[order]
    yt, yc = y * t, y * (1 - t)
    idx = np.r_[np.where(np.diff(uplift))[0], uplift.size - 1]
    n_t = np.cumsum(t)[idx]
    n_all = idx + 1.0
    n_c = n_all - n_t
    y_t, y_c = np.cumsum(yt)[idx], np.cumsum(yc)[idx]
    vals = y_t - y_c * np.divide(n_t, n_c, out=np.zeros_like(n_t), where=n_c != 0)
    return np.r_[0, n_all], np.r_[0, vals]


def uplift_curve(y, uplift, t):
    y, uplift, t = np.asarray(y, float), np.asarray(uplift, float), np.asarray(t, float)
    order = np.argsort(uplift, kind="mergesort")[::-1]
    y, uplift, t = y[order], uplift[order], t[order]
    idx = np.r_[np.where(np.diff(uplift))[0], uplift.size - 1]
    n_t = np.cumsum(t)[idx]
    n_all = idx + 1.0
    n_c = n_all - n_t
    y_t, y_c = np.cumsum(y * t)[idx], np.cumsum(y * (1 - t))[idx]
    r = np.divide(y_t, n_t, out=np.zeros_like(n_t), where=n_t != 0) - \
        np.divide(y_c, n_c, out=np.zeros_like(n_c), where=n_c != 0)
    return np.r_[0, n_all], np.r_[0, r * n_all]


def _normalized(curve, y, uplift, t) -> float:
    y, t = np.asarray(y, float), np.asarray(t, float)
    xa, ya = curve(y, uplift, t)
    xp, yp = curve(y, y * t - y * (1 - t), t)   # perfect: treated responders first, control responders last
    base = _auc([0, xp[-1]], [0, yp[-1]])
    perfect = _auc(xp, yp) - base
    return (_auc(xa, ya) - base) / perfect if perfect else float("nan")


def qini_auc(y, uplift, t) -> float:
    return _normalized(qini_curve, y, uplift, t)


def uplift_auc(y, uplift, t) -> float:
    return _normalized(uplift_curve, y, uplift, t)


def uplift_at_k(y, uplift, t, k: float = 0.3) -> float:
    y, t = np.asarray(y, float), np.asarray(t, float)
    n = max(1, int(round(k * len(y))))
    top = np.argsort(-np.asarray(uplift, float), kind="mergesort")[:n]
    yt, tt = y[top], t[top]
    if tt.sum() == 0 or (1 - tt).sum() == 0:
        return float("nan")
    return float(yt[tt == 1].mean() - yt[tt == 0].mean())


def deciles(y, uplift, t, q: int = 10) -> list[dict]:
    y, t, u = np.asarray(y, float), np.asarray(t, float), np.asarray(uplift, float)
    order = np.argsort(-u, kind="mergesort")
    out = []
    for k, part in enumerate(np.array_split(order, q)):
        yt, tt = y[part], t[part]
        rt = yt[tt == 1].mean() if (tt == 1).any() else float("nan")
        rc = yt[tt == 0].mean() if (tt == 0).any() else float("nan")
        out.append({"decile": k + 1, "n": int(len(part)), "n_treated": int(tt.sum()), "n_control": int((1 - tt).sum()),
                    "rate_treated": round(float(rt), 4), "rate_control": round(float(rc), 4),
                    "observed_uplift": round(float(rt - rc), 4), "predicted_uplift": round(float(u[part].mean()), 4)})
    return out


def ipw_gain(y, t, e: float) -> np.ndarray:
    """Per-row IPW contribution to (value if contacted - value if not): mean over a set = uplift in that set."""
    y, t = np.asarray(y, float), np.asarray(t, float)
    return y * t / e - y * (1 - t) / (1 - e)


def cost_curve(y, uplift, t, e: float, steps: int = 20) -> dict:
    """Extra conversions (IPW estimate) when the top k% by predicted uplift get the offer, k = 5%..100%."""
    g = ipw_gain(y, t, e)
    order = np.argsort(-np.asarray(uplift, float), kind="mergesort")
    cum = np.cumsum(g[order])
    n = len(order)
    ks = np.linspace(0, 1, steps + 1)
    sends = (ks * n).round().astype(int)
    extra = np.r_[0, cum[np.clip(sends[1:] - 1, 0, n - 1)]]
    total = extra[-1]
    # AUCC: area under (sends/n, extra/total) normalized so random targeting (the straight line) = 0.5
    aucc = _auc(ks, extra / total) if total > 0 else float("nan")
    return {"share_contacted": [round(float(k), 3) for k in ks], "sends": sends.tolist(),
            "extra_conversions": [round(float(v), 1) for v in extra], "aucc": round(float(aucc), 4)}


def replay(y, t, e: float, policies: dict[str, np.ndarray], mu0=None, mu1=None, boot: int = 300,
           seed: int = 0) -> dict:
    """Off-policy value of binary policies (1 = send the offer) on a randomized log.

    Returns per policy: sends, and extra conversions per 1,000 sends vs sending nothing (IPS, SNIPS, DR), plus
    total extra conversions (DR) with a 90% bootstrap interval. mu0/mu1: reward model predictions for DR."""
    y, t = np.asarray(y, float), np.asarray(t, float)
    n = len(y)
    if mu0 is None or mu1 is None:
        mu0 = np.full(n, y[t == 0].mean())
        mu1 = np.full(n, y[t == 1].mean())
    # per-row DR scores for "send" and "don't send"
    dr1 = mu1 + t * (y - mu1) / e
    dr0 = mu0 + (1 - t) * (y - mu0) / (1 - e)
    w1, w0 = t / e, (1 - t) / (1 - e)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, (boot, n)) if boot else None
    out = {}
    for name, pi in policies.items():
        pi = np.asarray(pi, float)
        sends = float(pi.sum())
        row_dr = pi * (dr1 - dr0)                      # extra conversions contributed by each row
        row_ips = pi * (y * w1 - y * w0)
        # SNIPS: self-normalized values of the policy and of "no offer", difference
        wp = pi * w1 + (1 - pi) * w0
        v_snips = (wp * y).sum() / wp.sum() - (w0 * y).sum() / w0.sum()
        res = {"sends": int(sends), "share_contacted": round(sends / n, 4)}
        if sends > 0:
            per = 1000.0 / sends
            res.update({"extra_per_1000_ips": round(row_ips.sum() * per, 2),
                        "extra_per_1000_snips": round(v_snips * n * per, 2),
                        "extra_per_1000_dr": round(row_dr.sum() * per, 2),
                        "extra_total_dr": round(float(row_dr.sum()), 1)})
            if boot:
                bs = row_dr[idx].sum(axis=1) * per
                lo, hi = np.percentile(bs, [5, 95])
                res["extra_per_1000_dr_ci90"] = [round(float(lo), 2), round(float(hi), 2)]
        else:
            res.update({"extra_per_1000_ips": 0.0, "extra_per_1000_snips": 0.0, "extra_per_1000_dr": 0.0,
                        "extra_total_dr": 0.0})
        out[name] = res
    out["_baseline_conversions_per_1000_no_offer"] = round(float(dr0.mean() * 1000), 1)
    return out


def bootstrap_qini(y, uplift, t, boot: int = 100, seed: int = 0) -> list[float]:
    """90% bootstrap interval of the normalized Qini on the test set."""
    y, t, u = np.asarray(y, float), np.asarray(t, float), np.asarray(uplift, float)
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(boot):
        i = rng.integers(0, len(y), len(y))
        vals.append(qini_auc(y[i], u[i], t[i]))
    lo, hi = np.nanpercentile(vals, [5, 95])
    return [round(float(lo), 4), round(float(hi), 4)]
