""""Can we prove it at your size?" card (research top 3, #3).

Before a campaign: the smallest lift (percentage points of 7-day return) the venue's own control group can detect,
how a larger control share, CUPAC and a prior pooled from similar venues narrow the interval.

- MDE: two-proportion test, alpha 0.05 two-sided, power 80%; variance of the treated arm taken at p0 + MDE
  (solved by fixed-point). 2,000 guests, 8% base rate: 5.84 pp with a 10% control, 4.45 pp with 20%.
- CUPAC: the no-offer return prediction is a pre-period covariate; the variance shrinks by (1 - R^2), R^2 measured
  on the most recent campaign's control group with a model fit on older campaigns only (out of sample).
- Network prior (empirical Bayes): theta_post = w * own + (1 - w) * mu, w = tau^2 / (tau^2 + se^2), posterior sd
  = sqrt(w) * se. mu and tau come from other venues' measured lifts (DerSimonian-Laird moments). Delever's real
  campaign results are not available yet, so the network here is SIMULATED and labelled as such everywhere.
"""
from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np

Z = NormalDist()


def mde_pp(n: int, control_share: float, base_rate: float, alpha: float = 0.05, power: float = 0.8,
           variance_factor: float = 1.0) -> float:
    """Minimum detectable lift in percentage points (absolute)."""
    nc = max(1.0, n * control_share)
    nt = max(1.0, n - nc)
    p0 = min(max(base_rate, 1e-4), 0.999)
    z = Z.inv_cdf(1 - alpha / 2) + Z.inv_cdf(power)
    d = z * math.sqrt(variance_factor * (p0 * (1 - p0) / nc + p0 * (1 - p0) / nt))
    for _ in range(100):
        p1 = min(p0 + d, 0.999)
        d_new = z * math.sqrt(variance_factor * (p0 * (1 - p0) / nc + p1 * (1 - p1) / nt))
        if abs(d_new - d) < 1e-9:
            break
        d = d_new
    return 100 * d


def se_pp(n: int, control_share: float, base_rate: float, lift_pp: float, variance_factor: float = 1.0) -> float:
    nc = max(1.0, n * control_share)
    nt = max(1.0, n - nc)
    p0 = base_rate
    p1 = min(max(p0 + lift_pp / 100, 1e-4), 0.999)
    return 100 * math.sqrt(variance_factor * (p0 * (1 - p0) / nc + p1 * (1 - p1) / nt))


def simulated_network(n_venues: int = 40, mu_pp: float = 4.0, tau_pp: float = 2.0, base_rate: float = 0.08,
                      control_share: float = 0.2, seed: int = 11) -> dict:
    """SIMULATED stand-in for Delever's network: venues of Delever-like size each ran one test with a control
    group; we only see their noisy measured lifts and standard errors, and estimate mu and tau from them."""
    rng = np.random.default_rng(seed)
    sizes = np.clip(rng.lognormal(math.log(2500), 0.7, n_venues), 400, 20000).astype(int)
    base = np.clip(rng.normal(base_rate, 0.02, n_venues), 0.02, 0.25)
    true = rng.normal(mu_pp, tau_pp, n_venues)
    se = np.array([se_pp(int(s), control_share, float(b), float(t)) for s, b, t in zip(sizes, base, true)])
    measured = true + rng.normal(0, se)
    w = 1 / se ** 2
    mu_fixed = float((w * measured).sum() / w.sum())
    q = float((w * (measured - mu_fixed) ** 2).sum())
    tau2 = max(0.0, (q - (n_venues - 1)) / (w.sum() - (w ** 2).sum() / w.sum()))
    w_re = 1 / (se ** 2 + tau2)
    mu = float((w_re * measured).sum() / w_re.sum())
    return {"simulated": True, "venues": n_venues, "median_guests": int(np.median(sizes)),
            "mu_pp": round(mu, 2), "tau_pp": round(math.sqrt(tau2), 2),
            "mu_se_pp": round(float(math.sqrt(1 / w_re.sum())), 2),
            "truth_used_to_simulate": {"mu_pp": mu_pp, "tau_pp": tau_pp}}


def card(guests: int, base_rate: float = 0.08, control_share: float | None = None, cupac_r2: float = 0.0,
         network: dict | None = None, expected_lift_pp: float | None = None) -> dict:
    """The card's numbers. control_share None -> the recommendation (20% under 10k guests, else 10%)."""
    rec = 0.20 if guests < 10_000 else 0.10
    cs = rec if control_share is None else control_share
    net = network or simulated_network(base_rate=base_rate, control_share=cs)
    lift = net["mu_pp"] if expected_lift_pp is None else expected_lift_pp
    vf = max(0.0, 1.0 - max(0.0, min(cupac_r2, 0.95)))
    se_alone = se_pp(guests, cs, base_rate, lift)
    se_cupac = se_pp(guests, cs, base_rate, lift, vf)
    tau2 = net["tau_pp"] ** 2 + net["mu_se_pp"] ** 2
    w = tau2 / (tau2 + se_cupac ** 2) if tau2 > 0 else 0.0
    se_post = math.sqrt(w) * se_cupac
    z95 = Z.inv_cdf(0.975)
    return {
        "guests": int(guests), "base_rate": round(base_rate, 4), "control_share": cs,
        "recommended_control_share": rec,
        "mde_pp": {"control_10": round(mde_pp(guests, 0.10, base_rate), 2),
                   "control_20": round(mde_pp(guests, 0.20, base_rate), 2),
                   "chosen": round(mde_pp(guests, cs, base_rate), 2),
                   "chosen_with_cupac": round(mde_pp(guests, cs, base_rate, variance_factor=vf), 2)},
        "expected_lift_pp": round(lift, 2),
        "interval95_pp": {"alone": round(z95 * se_alone, 2), "with_cupac": round(z95 * se_cupac, 2),
                          "with_network_prior": round(z95 * se_post, 2)},
        "cupac_r2": round(cupac_r2, 3),
        "weight_on_own_result": round(w, 3),
        "network": net,
        "guests_needed_for_mde": {f"{pp}pp": guests_for_mde(pp, cs, base_rate) for pp in (2, 3, 5)},
    }


def guests_for_mde(target_pp: float, control_share: float, base_rate: float) -> int:
    lo, hi = 50, 5_000_000
    while lo < hi:
        mid = (lo + hi) // 2
        if mde_pp(mid, control_share, base_rate) <= target_pp:
            hi = mid
        else:
            lo = mid + 1
    return int(lo)


def plain_uz(c: dict) -> str:
    m = c["mde_pp"]
    iv = c["interval95_pp"]
    n = f"{c['guests']:,}".replace(",", " ")
    return (f"{n} mehmon, {c['control_share']:.0%} nazorat: o'zingiz {m['chosen']:.1f} p.p. dan katta "
            f"o'sishni isbotlay olasiz (10% nazoratda {m['control_10']:.1f}, 20% da {m['control_20']:.1f}). "
            f"Natija oralig'i ±{iv['alone']:.1f} p.p.; CUPAC bilan ±{iv['with_cupac']:.1f}; o'xshash restoranlar "
            f"tajribasi bilan ±{iv['with_network_prior']:.1f} p.p. (tarmoq hozircha SIMULYATSIYA).")
