"""Guest scoring + uplift on campaigns with a random control group.

p0(x)       = P(order within 7 days | no contact)
p1(x, d, c) = P(order within 7 days | offer d%, channel c)
uplift      = p1 - p0  (the part of the return caused by the offer)

Two learners: S-learner (default, one LightGBM with treatment/discount/channel features and monotone
constraints) and T-learner (separate control / contacted models). On the simulator's hidden truth the
S-learner recovers guest-level uplift about 2x better (MAE 0.022 vs 0.044, Spearman 0.79 vs 0.53) and
does not inflate the top of the ranking, which matters because the planner picks the top. Switch with
REFILL_UPLIFT=t.

Real randomized data (`refill validate`, held-out 30%, see VALIDATION.md): the S-learner has the best mean
rank over Hillstrom, X5, Lenta and Criteo and the smallest train/test gap, so it stays the default. It
loses clearly on X5 (rich purchase history: DR / S+DR blend rank better there); T/X/DR overfit on Lenta.

Only campaigns with a random control group are used for training: without a control group the
effect cannot be separated from guests who would have come anyway.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import lightgbm as lgb
import numpy as np
import pandas as pd

from .. import db
from ..config import CAMPAIGN_WINDOW_DAYS, CHANNELS
from .guests import FEATURES, guest_features

CH_CODE = {c: i for i, c in enumerate(CHANNELS)}

# Default learner, re-checked by `refill validate` on public randomized campaigns (VALIDATION.md).
DEFAULT_KIND = "s"
# Public-data learner -> production learner that serves it here (multi-action: discount x channel).
# x/dr/s_dr have no multi-action production twin yet; they map to the closest one, stated in VALIDATION.md.
PUBLIC_TO_PRODUCTION = {"s": "s", "t": "t", "x": "t", "dr": "s", "s_dr": "s"}


def training_rows(con=None) -> pd.DataFrame:
    camps = db.df("SELECT campaign_id, start_at FROM campaigns WHERE has_control AND status IN ('done','running')",
                  con=con)
    rows = []
    for c in camps.itertuples():
        a = db.df(
            """
            SELECT a.guest_ref, a.variant, a.channel, a.discount_pct,
                   coalesce(e.status, 'none') AS send_status,
                   EXISTS (SELECT 1 FROM orders o WHERE o.guest_ref = a.guest_ref
                           AND o.created_at >= ?::TIMESTAMP AND o.created_at < ?::TIMESTAMP + to_days(?)) AS y
            FROM campaign_assignments a
            LEFT JOIN outreach_events e ON e.campaign_id = a.campaign_id AND e.guest_ref = a.guest_ref
            WHERE a.campaign_id = ?
            """,
            [c.start_at, c.start_at, CAMPAIGN_WINDOW_DAYS, c.campaign_id],
            con=con,
        )
        f = guest_features(c.start_at, a.guest_ref.tolist(), con=con)
        a = a.merge(f, on="guest_ref", how="inner")
        a["campaign_id"] = c.campaign_id
        rows.append(a)
    if not rows:
        return pd.DataFrame()
    df = pd.concat(rows, ignore_index=True)
    df["treated"] = df["variant"] != "control"
    # intention-to-treat: failed deliveries stay in the treated arm (that is what the owner pays for)
    df["y"] = df["y"].astype(int)
    return df


def _clf(n=300, leaves=7, mcs=100, mono=None):
    return lgb.LGBMClassifier(n_estimators=n, learning_rate=0.03, num_leaves=leaves, min_child_samples=mcs,
                              subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=2.0,
                              monotone_constraints=mono, verbose=-1, n_jobs=4)


NO_CH = len(CHANNELS)  # channel code for "not contacted"


@dataclass
class UpliftModel:
    """kind='s': one model f(x, treated, discount, channel), uplift = f(x,1,d,c) - f(x,0,0,-).
    kind='t': m0 on control rows, m1 on contacted rows, uplift = m1 - m0.
    Both use monotone constraints (more discount / being contacted never lowers the return chance)."""

    kind: str
    m: lgb.LGBMClassifier | None
    m0: lgb.LGBMClassifier | None
    m1: lgb.LGBMClassifier | None
    n_control: int
    n_treated: int
    channels_seen: list[str]
    discounts_seen: list[int]
    ate: dict = field(default_factory=dict)
    prior: bool = False  # True when borrowed from the simulator (no randomized test on this data yet)

    @staticmethod
    def _design(X: pd.DataFrame, treated, discount, channel, with_treated: bool = True) -> pd.DataFrame:
        Z = X[FEATURES].copy()
        n = len(Z)
        t = np.broadcast_to(np.asarray(treated, dtype=float), n)
        if with_treated:
            Z["treated"] = t
        Z["discount_pct"] = np.broadcast_to(np.asarray(discount, dtype=float), n) * (t > 0)
        ch = np.broadcast_to(np.asarray(channel, dtype=object), n)
        codes = [CH_CODE.get(c, NO_CH) if tt > 0 else NO_CH for c, tt in zip(ch, t)]
        Z["channel"] = pd.Categorical(codes, categories=list(range(NO_CH + 1)))
        return Z

    def p0(self, X: pd.DataFrame) -> np.ndarray:
        if self.kind == "s":
            return self.m.predict_proba(self._design(X, 0, 0, None))[:, 1]
        return self.m0.predict_proba(X[FEATURES])[:, 1]

    def p1(self, X: pd.DataFrame, discount, channel) -> np.ndarray:
        if self.kind == "s":
            return self.m.predict_proba(self._design(X, 1, discount, channel))[:, 1]
        return self.m1.predict_proba(self._design(X, 1, discount, channel, with_treated=False))[:, 1]

    def uplift(self, X: pd.DataFrame, discount, channel, p0: np.ndarray | None = None) -> np.ndarray:
        base = self.p0(X) if p0 is None else p0
        return self.p1(X, discount, channel) - base


def train(con=None, kind: str | None = None, rows: pd.DataFrame | None = None) -> UpliftModel | None:
    """kind: 's' (default: best recovery of the simulator's true uplift) or 't' (classic T-learner).
    rows: training rows to use instead of all campaigns (the held-out replay trains on older campaigns only)."""
    import os

    kind = (kind or os.environ.get("REFILL_UPLIFT", DEFAULT_KIND)).lower()
    df = training_rows(con) if rows is None else rows
    if df.empty or df["treated"].sum() < 200 or (~df["treated"]).sum() < 100:
        return None
    ctrl = df[~df.treated]
    trt = df[df.treated]
    nf = len(FEATURES)
    model = UpliftModel(kind=kind, m=None, m0=None, m1=None, n_control=len(ctrl), n_treated=len(trt),
                        channels_seen=sorted(trt.channel.dropna().unique().tolist()),
                        discounts_seen=sorted(trt.discount_pct.unique().astype(int).tolist()))
    if kind == "s":
        Z = UpliftModel._design(df, df.treated.to_numpy(), df.discount_pct.to_numpy(), df.channel.to_numpy())
        model.m = _clf(600, 7, 100, mono=[0] * nf + [1, 1, 0])
        model.m.fit(Z, df["y"], categorical_feature=["channel"])
    else:
        model.m0 = _clf(300, 7, 100)
        model.m0.fit(ctrl[FEATURES], ctrl["y"])
        X1 = UpliftModel._design(trt, 1, trt["discount_pct"].to_numpy(), trt["channel"].to_numpy(), with_treated=False)
        model.m1 = _clf(400, 7, 100, mono=[0] * nf + [1, 0])
        model.m1.fit(X1, trt["y"], categorical_feature=["channel"])
    base = ctrl["y"].mean()
    model.ate = {
        "control_rate": round(float(base), 4),
        "by_discount": {int(d): round(float(g["y"].mean() - base), 4) for d, g in trt.groupby("discount_pct")},
        "by_channel": {c: round(float(g["y"].mean() - base), 4) for c, g in trt.groupby("channel")},
    }
    return model
