"""Quiet hours on the test simulator: quiet slots vs capacity, offers under the margin floor / headroom / stop-list /
budget, the push -> Telegram -> SMS cascade, the weekly frequency cap, the send window, Mindbox controls, and the
measured uplift recovering the simulator's hidden true uplift."""
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from refill.analytics.guests import guest_profile
from refill.analytics.planner import stop_list_today
from refill.campaigns import controls, measure
from refill.campaigns import store as cstore
from refill.quiet import report as qreport
from refill.quiet.plan import TARGET_UTIL, QuietParams, plan, public
from refill.quiet.run import launch

Z95 = 1.959963984540054


@pytest.fixture(scope="module")
def qp(sim):
    p = plan(QuietParams(day="tomorrow", budget_uzs=1_000_000))
    assert "error" not in p, p
    return p


def _treated(p):
    a = p["_assignments"]
    return a[a.arm == "treated"]


def test_slots_are_quiet_and_never_overfilled(qp):
    bs = [b for b in qp["branches"] if b["offers"]]
    assert bs
    for b in bs:
        assert b["util_before"] < 0.5
        slot = [c for c in b["curve"] if c["in_slot"]]
        assert 2 <= len(slot) <= 3
        assert all(c["after"] <= max(TARGET_UTIL * c["capacity"], c["before"]) + 1e-6 for c in slot)
        assert b["expected_slot_orders"] <= b["headroom_orders"] + 1e-6
        assert b["util_after"] > b["util_before"]


def test_offers_respect_floor_budget_stoplist_window(qp):
    t = _treated(qp)
    assert len(t) > 100
    assert ((t.aov * t.margin_est - t.cost_per_order) / t.aov >= qp["margin_floor_pct"] - 1e-3).all()
    assert t.discount_pct.max() <= qp["max_discount_pct"]
    assert qp["expected"]["spend_uzs"] <= qp["budget_uzs"]
    stop = stop_list_today(date.fromisoformat(qp["day"]))
    assert stop, "the simulator puts dishes on tomorrow's stop-list"
    for r in t.itertuples():
        bad = stop.get(r.branch_id, set())
        assert r.dish_id not in bad and not (isinstance(r.gift_item, str) and r.gift_item in bad)
    hrs = pd.to_datetime(t.send_at).map(lambda x: x.hour + x.minute / 60)
    assert ((hrs >= 9) & (hrs < 18)).all()  # sent 09:00-18:00, valid for the (later) slot
    assert t.promo_code.is_unique and all(c in m for c, m in zip(t.promo_code, t.message))
    assert not t.message.str.contains(r"\+998").any()
    assert set(t.tier) <= {"high", "medium"}  # guests who don't react to a discount get none


def test_channel_cascade(qp):
    t = _treated(qp)
    pr = guest_profile().set_index("guest_ref").loc[t.guest_ref]
    push = pr.consent_push.fillna(False).astype(bool).to_numpy()
    tg = pr.consent_telegram.fillna(False).astype(bool).to_numpy()
    ch = t.channel.to_numpy()
    assert (ch[push] == "push").all()
    assert (ch[~push & tg] == "telegram").all()
    assert not ((ch == "sms") & (push | tg)).any()  # SMS only for guests unreachable elsewhere


def test_frequency_cap_across_campaigns(qp):
    t = _treated(qp)
    at = (pd.Timestamp(t.send_at.min()).to_pydatetime() - timedelta(days=2)).isoformat()
    two = t[t.channel != "sms"].guest_ref.head(40).tolist()
    one_sms = t[t.channel == "sms"].guest_ref.head(20).tolist()
    rows = [(g, ch, at) for g in two for ch in ("push", "telegram")] + [(g, "sms", at) for g in one_sms]
    cstore.record_contacts("test-cap", "test", rows)
    try:
        p2 = plan(QuietParams(day="tomorrow", seed=99))
        t2 = _treated(p2)
        assert not set(two) & set(t2.guest_ref)
        assert not set(one_sms) & set(t2[t2.channel == "sms"].guest_ref)
        assert p2["excluded"]["frequency_cap"] >= len(two)
    finally:
        cstore.delete_run("test-cap")


def test_global_control_is_5_percent():
    share = np.mean([controls.in_global_control(f"g_{i:06d}") for i in range(20000)])
    assert 0.045 < share < 0.055


def test_local_control_rule_and_turn_off_when_proven(sim):
    def fake(run_id, kind, diff, se, n):
        cstore.save_run(run_id, kind, {}, {"results": {"local": {"primary": {
            "diff": diff, "se": se, "n_treated": n, "n_control": n, "mean_control": 0.05}}}}, [])

    try:
        fake("weak-0", "t_weak", 0.003, 0.01, 300)
        assert controls.local_control("t_weak", 500)["share"] == 0.5     # small segment: 50/50
        assert controls.local_control("t_weak", 5000)["share"] == 0.1    # large segment: 90/10
        fake("strong-0", "t_strong", 0.03, 0.004, 3000)
        fake("strong-1", "t_strong", 0.028, 0.004, 3000)
        c = controls.local_control("t_strong", 5000)
        assert c["rule"] == "proven" and c["share"] == 0.0
        assert c["evidence"]["guests"] >= c["evidence"]["guests_needed"]
        # a rerun of a run never counts as evidence for itself
        assert controls.evidence("t_strong", exclude_run="strong-1")["runs"] == 1
        assert controls.local_control("t_strong", 5000, override=0.2)["share"] == 0.2
    finally:
        for r in ("weak-0", "strong-0", "strong-1"):
            cstore.delete_run(r)


def test_measured_uplift_recovers_true_uplift(qp):
    """Several simulated outcome draws: the mean measured lift (treated vs local control) is within 2.5 standard
    errors of the simulator's true lift, and the true lift sits inside most 95% intervals."""
    diffs, ses, inside = [], [], 0
    for seed in (1, 2, 3, 4):
        s = launch(qp, use_services=False, outcome_seed=seed, log=lambda *_: None)
        tr = s["truth"]
        lo, hi = tr["measured_ci95_pp"]
        diffs.append(tr["measured_uplift_pp"] - tr["true_uplift_pp"])
        ses.append((hi - lo) / (2 * Z95))
        inside += bool(tr["true_inside_ci"])
    se_mean = math.sqrt(sum(x * x for x in ses)) / len(ses)
    assert abs(np.mean(diffs)) < 2.5 * se_mean, (diffs, se_mean)
    assert inside >= 3
    assert s["truth"]["true_uplift_pp"] > 0


def test_results_report_guardrail_cannibalization_and_earned(qp):
    s = launch(qp, use_services=False, log=lambda *_: None)
    loc = s["results"]["local"]
    assert loc["control"] > 0 and loc["treated"] == s["sent"]
    assert loc["guardrail"]["ok"] and loc["guardrail"]["margin_pct"] >= qp["margin_floor_pct"]
    assert "cannibalized_orders" in loc and loc["slot_orders_extra"]["value"] is not None
    assert s["results"]["global"]["global_control"] > 0
    txt = qreport.results_text(s)
    assert "Natija" in txt and "kannibalizatsiya" in txt and "Isbot" in txt and "+998" not in txt
    assert qreport.brief_lines(qp) and "yuklamada" in qreport.brief_lines(qp)[0]
    e = measure.earned()
    assert e["runs"] >= 1
    lo, hi = e["incremental_orders_ci95"]
    assert lo <= e["incremental_orders"] <= hi
    assert public(qp)["sample_offers"]


def test_quiet_approval_flow(qp):
    from refill.agent import approval
    from refill.tools.registry import call

    r = call("request_quiet_hours_launch", {"plan_id": qp["plan_id"]})
    assert r["status"] == "pending" and r["kind"] == "launch_quiet_hours"
    out = approval.decide(r["approval_id"], True, by="test")
    assert out["status"] == "executed", out
    res = call("quiet_hours_results")
    assert res["results"]["local"]["treated"] > 0
