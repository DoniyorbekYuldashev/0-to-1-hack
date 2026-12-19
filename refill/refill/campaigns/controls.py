"""Mindbox-style controls shared by every campaign.

- Global control: a fixed 5% of guests (hash of guest_ref) never receives any Refill campaign. Comparing the targeted
  guests with the targeted global-control guests measures everything Refill did together ("Refill earned you").
- Local control per campaign: 50/50 when the segment is small (< 2,000 eligible guests), 90/10 otherwise. Once the
  campaign type's effect is proven (pooled lift's 95% interval above zero AND enough guests for that lift by the
  power formula), the local control is turned off; the global control keeps measuring.
- Frequency cap across all campaigns: at most 2 promo messages per guest per 7 days, of which at most 1 SMS
  (Mindbox's restaurant case: ~2 pushes + 1 email a week).
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..analytics import power
from . import store

GLOBAL_CONTROL_SHARE = 0.05
GLOBAL_SALT = "refill-global-control-v1"
SMALL_SEGMENT = 2000
SMALL_SHARE, LARGE_SHARE = 0.50, 0.10
Z95 = 1.959963984540054


def uniform(key: str) -> float:
    """Deterministic uniform(0, 1) from a string."""
    return int(hashlib.sha256(key.encode()).hexdigest()[:13], 16) / 16 ** 13


def in_global_control(guest_ref: str) -> bool:
    return uniform(f"{GLOBAL_SALT}:{guest_ref}") < GLOBAL_CONTROL_SHARE


def in_local_control(run_key: str, guest_ref: str, share: float) -> bool:
    return share > 0 and uniform(f"local:{run_key}:{guest_ref}") < share


def evidence(kind: str, exclude_run: str | None = None) -> dict:
    """Pooled local-control evidence of all earlier runs of this campaign type (primary metric: orders per guest).
    A rerun of the same run (same run key) does not count as evidence for itself."""
    est, w_sum, n_t, n_c, runs_used, base_num = 0.0, 0.0, 0, 0, 0, 0.0
    shares = []
    for r in store.runs(kind):
        if exclude_run and r["run_id"] == exclude_run:
            continue
        loc = ((r.get("summary") or {}).get("results") or {}).get("local") or {}
        p = loc.get("primary") or {}
        if not p.get("se") or not p.get("n_control"):
            continue
        w = 1.0 / p["se"] ** 2
        est += w * p["diff"]
        w_sum += w
        n_t += p["n_treated"]
        n_c += p["n_control"]
        base_num += p["mean_control"] * p["n_control"]
        shares.append(p["n_control"] / (p["n_control"] + p["n_treated"]))
        runs_used += 1
    if not w_sum:
        return {"runs": 0, "proven": False}
    lift = est / w_sum
    se = math.sqrt(1.0 / w_sum)
    base = base_num / max(n_c, 1)
    share = sum(shares) / len(shares)
    lift_pp = 100 * lift
    need = power.guests_for_mde(lift_pp, share, min(max(base, 0.005), 0.9)) if lift_pp > 0.05 else None
    proven = bool(lift - Z95 * se > 0 and need is not None and n_t + n_c >= need)
    return {"runs": runs_used, "guests": n_t + n_c, "lift_pp": round(lift_pp, 2),
            "ci95_pp": [round(100 * (lift - Z95 * se), 2), round(100 * (lift + Z95 * se), 2)],
            "guests_needed": need, "control_share": round(share, 2), "proven": proven}


def local_control(kind: str, n_eligible: int, override: float | None = None, exclude_run: str | None = None) -> dict:
    """The local control share for the next run of this campaign type, and why."""
    if override is not None:
        return {"share": float(override), "rule": "owner", "reason": f"set by the owner: {override:.0%}"}
    ev = evidence(kind, exclude_run)
    if ev.get("proven"):
        return {"share": 0.0, "rule": "proven", "evidence": ev,
                "reason": (f"effect proven over {ev['runs']} runs ({ev['guests']:,} guests, {ev['lift_pp']:+.1f} pp, "
                           f"95% CI {ev['ci95_pp'][0]:+.1f}..{ev['ci95_pp'][1]:+.1f}; needed {ev['guests_needed']:,}): "
                           "local control off, the 5% global control keeps measuring")}
    small = n_eligible < SMALL_SEGMENT
    share = SMALL_SHARE if small else LARGE_SHARE
    return {"share": share, "rule": "small_segment" if small else "large_segment", "evidence": ev,
            "reason": (f"{n_eligible:,} eligible guests: {'small' if small else 'large'} segment -> "
                       f"{int(100 * (1 - share))}/{int(100 * share)} split")}


@dataclass
class FrequencyCap:
    total_per_week: int = 2
    sms_per_week: int = 1
    days: int = 7

    def counts(self, at: datetime, exclude_run: str | None = None) -> tuple[Counter, Counter]:
        start = (at - timedelta(days=self.days)).isoformat()
        rows = store.contacts_between(start, at.isoformat(), exclude_run=exclude_run)
        total, sms = Counter(), Counter()
        for r in rows:
            total[r["guest_ref"]] += 1
            if r["channel"] == "sms":
                sms[r["guest_ref"]] += 1
        return total, sms

    def describe(self) -> str:
        return f"<= {self.total_per_week} promo messages per guest per {self.days} days, of them <= {self.sms_per_week} SMS"
