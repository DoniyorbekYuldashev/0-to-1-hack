"""Four uplift learners for one binary treatment (offer vs no offer), same LightGBM settings for all.

S  one model f(x, t); uplift = f(x, 1) - f(x, 0). Refill's production learner: same hyper-parameters and the same
   monotone constraint (being contacted never lowers the return chance), so the comparison is fair to it.
T  m0 on control rows, m1 on treated rows; uplift = m1 - m0.
X  Kuenzel et al. 2019: impute individual effects with the other arm's model, regress them, blend by propensity.
   Built for unbalanced arms (Refill runs 80/20 or 90/10).
DR doubly robust (AIPW) pseudo-outcome with 2-fold cross-fitting, then one regression on x (Kennedy 2020).
   Propensity is the known randomization share, so the pseudo-outcome is unbiased whatever the outcome models do.

All take numpy/pandas X (numeric), t in {0,1}, y in {0,1}; `predict(X)` returns the uplift per row.
"""
from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..analytics.uplift import _clf

LEARNERS = ("s", "t", "x", "dr", "s_dr")
NAMES = {"s": "S-learner (Refill)", "t": "T-learner", "x": "X-learner", "dr": "DR-learner",
         "s_dr": "S+DR blend"}


def _reg(n=300, leaves=7, mcs=100):
    return lgb.LGBMRegressor(n_estimators=n, learning_rate=0.03, num_leaves=leaves, min_child_samples=mcs,
                             subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=2.0, verbose=-1,
                             n_jobs=4)


def _df(X) -> pd.DataFrame:
    return X if isinstance(X, pd.DataFrame) else pd.DataFrame(np.asarray(X, dtype=np.float32))


def _p(m, X) -> np.ndarray:
    return m.predict_proba(X)[:, 1]


class Learner:
    kind = "?"

    def fit(self, X, t, y) -> "Learner":
        raise NotImplementedError

    def predict(self, X) -> np.ndarray:
        raise NotImplementedError


class SLearner(Learner):
    """Refill's learner: `_clf(600, 7, 100)` with a `treated` column, monotone +1 in treated."""

    kind = "s"

    def fit(self, X, t, y):
        Z = _df(X).copy()
        Z["__treated"] = np.asarray(t, dtype=np.float32)
        self.m = _clf(600, 7, 100, mono=[0] * (Z.shape[1] - 1) + [1])
        self.m.fit(Z, np.asarray(y))
        return self

    def _with(self, X, v):
        Z = _df(X).copy()
        Z["__treated"] = np.float32(v)
        return Z

    def predict(self, X):
        return _p(self.m, self._with(X, 1)) - _p(self.m, self._with(X, 0))

    def mu(self, X):
        return _p(self.m, self._with(X, 0)), _p(self.m, self._with(X, 1))


class TLearner(Learner):
    kind = "t"

    def fit(self, X, t, y):
        X, t, y = _df(X), np.asarray(t), np.asarray(y)
        self.m0 = _clf(300, 7, 100).fit(X[t == 0], y[t == 0])
        self.m1 = _clf(400, 7, 100).fit(X[t == 1], y[t == 1])
        return self

    def predict(self, X):
        X = _df(X)
        return _p(self.m1, X) - _p(self.m0, X)

    def mu(self, X):
        X = _df(X)
        return _p(self.m0, X), _p(self.m1, X)


class XLearner(Learner):
    kind = "x"

    def fit(self, X, t, y):
        X, t, y = _df(X), np.asarray(t), np.asarray(y, dtype=float)
        self.e = float(t.mean())
        m0 = _clf(300, 7, 100).fit(X[t == 0], y[t == 0])
        m1 = _clf(400, 7, 100).fit(X[t == 1], y[t == 1])
        d1 = y[t == 1] - _p(m0, X[t == 1])      # treated: observed minus imputed no-offer outcome
        d0 = _p(m1, X[t == 0]) - y[t == 0]      # control: imputed offer outcome minus observed
        self.tau1 = _reg().fit(X[t == 1], d1)
        self.tau0 = _reg().fit(X[t == 0], d0)
        return self

    def predict(self, X):
        X = _df(X)
        # g(x) = e: weight the effect model learned on the *larger* arm's imputations more (Kuenzel's choice)
        return self.e * self.tau0.predict(X) + (1 - self.e) * self.tau1.predict(X)


class DRLearner(Learner):
    kind = "dr"

    def __init__(self, folds: int = 2, seed: int = 0):
        self.folds, self.seed = folds, seed

    def fit(self, X, t, y):
        X, t, y = _df(X), np.asarray(t), np.asarray(y, dtype=float)
        e = float(t.mean())
        rng = np.random.default_rng(self.seed)
        fold = rng.integers(0, self.folds, len(y))
        phi = np.zeros(len(y))
        for k in range(self.folds):
            tr, te = fold != k, fold == k
            m0 = _clf(300, 7, 100).fit(X[tr & (t == 0)], y[tr & (t == 0)])
            m1 = _clf(400, 7, 100).fit(X[tr & (t == 1)], y[tr & (t == 1)])
            mu0, mu1 = _p(m0, X[te]), _p(m1, X[te])
            tt, yy = t[te], y[te]
            phi[te] = mu1 - mu0 + tt * (yy - mu1) / e - (1 - tt) * (yy - mu0) / (1 - e)
        # pseudo-outcomes are noisy (scale 1/e): a strongly regularized final stage
        self.tau = _reg(300, 7, 400).fit(X, phi)
        return self

    def predict(self, X):
        return self.tau.predict(_df(X))


class SDRBlend(Learner):
    """Pre-specified blend (chosen before looking at the held-out results): the average of the S-learner (robust
    to noise, little overfitting) and the DR-learner (unbiased pseudo-outcomes, captures heterogeneity the S-learner
    regularizes away). Both predict uplift in probability units, so a plain mean is meaningful."""

    kind = "s_dr"

    def __init__(self, s: Learner | None = None, dr: Learner | None = None):
        self.s, self.dr = s, dr

    def fit(self, X, t, y):
        self.s = SLearner().fit(X, t, y)
        self.dr = DRLearner().fit(X, t, y)
        return self

    def predict(self, X):
        return 0.5 * (self.s.predict(X) + self.dr.predict(X))


def make(kind: str) -> Learner:
    return {"s": SLearner, "t": TLearner, "x": XLearner, "dr": DRLearner, "s_dr": SDRBlend}[kind]()
