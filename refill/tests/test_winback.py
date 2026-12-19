"""Win-back funnel on the test simulator: lapse detection, budget, Mindbox controls, frequency cap, proof, report.

The AI interview calls (wave 2) were removed in the Mindbox pivot: no test places a call.
"""
from collections import Counter

import pandas as pd
import pytest

from refill.campaigns import controls
from refill.campaigns import store as cstore
from refill.winback import report, simtruth
from refill.winback.channels import FallbackSms, get_channels
from refill.winback.funnel import FunnelParams, run
from refill.winback.lapse import find_lapsed, rhythm


class RecordingSms(FallbackSms):
    def __init__(self):
        super().__init__()
        self.sent = []

    def send(self, req):
        self.sent.append(req)
        return super().send(req)


@pytest.fixture(scope="module")
def funnel(sim):
    sms = RecordingSms()
    summary = run(FunnelParams(budget_uzs=1_000_000), channels={"sms": sms}, log=lambda *_: None)
    return summary, sms


def test_rhythm_uses_each_guests_own_gap(sim):
    from refill.analytics import models

    as_of = models.today()
    r = rhythm(as_of)
    lapsed = find_lapsed(as_of)
    assert len(lapsed) > 100
    assert (lapsed.n_orders >= 4).all()
    assert (lapsed.recency_days >= 3 * lapsed.median_gap.clip(lower=1) - 1e-9).all()
    assert set(lapsed.lapse_type) == {"abrupt", "fading"}
    # same silence, different rhythm: a guest on a 30-day rhythm silent for 40 days is NOT lapsed
    on_rhythm = r[(r.n_orders >= 4) & (r.overdue < 3) & (r.recency_days >= 30)]
    assert not lapsed.guest_ref.isin(on_rhythm.guest_ref).any()
    assert "phone" not in " ".join(lapsed.columns)


def test_fading_means_gaps_grew(sim):
    from refill.analytics import models

    lapsed = find_lapsed(models.today())
    fad = lapsed[lapsed.lapse_type == "fading"]
    abr = lapsed[lapsed.lapse_type == "abrupt"]
    assert fad.recent_gap_ratio.median() > abr.recent_gap_ratio.median()


def test_budget_controls_and_unique_codes(funnel):
    summary, sms = funnel
    sent = sms.sent
    assert sent and all(r["variant"] == "A" and r["channel"] == "sms" for r in sent)
    assert all(r["dry_run"] is True for r in sent)
    codes = [r["offer"]["promo_code"] for r in sent]
    assert len(set(codes)) == len(codes)
    assert all(r["consent"]["sms"] and not r["consent"]["call"] for r in sent)
    assert summary["planned_spend_uzs"] <= summary["budget_uzs"]
    assert set(Counter(r["offer"]["discount_pct"] for r in sent)) <= {10, 15, 20}
    # messages carry the guest's own code and never a phone number
    assert all(r["offer"]["promo_code"] in r["message"] and "+998" not in r["message"] for r in sent)
    # Mindbox controls: local control by the segment-size rule, the 5% global control is never contacted
    c = summary["control"]
    assert c["rule"] in ("small_segment", "large_segment")
    share = c["local_control"] / (c["local_control"] + c["treated"])
    assert abs(share - c["share"]) < 0.06
    rows = cstore.run_guests(summary["run_id"])
    gc = {g["guest_ref"] for g in rows if g["arm"] == "global_control"}
    assert gc and all(controls.in_global_control(x) for x in gc)
    assert not gc & {r["guest_ref"] for r in sent}
    assert not {g["guest_ref"] for g in rows if g["arm"] == "control"} & {r["guest_ref"] for r in sent}


def test_no_call_channel():
    assert set(get_channels(use_services=False)) == {"sms"}


def test_margin_floor_respected(funnel, sim):
    from refill import db
    from refill.analytics import models
    from refill.analytics.guests import guest_features

    summary, sms = funnel
    floor = float(db.scalar("SELECT margin_floor_pct FROM restaurants"))
    f = guest_features(models.today(), guest_refs=[r["guest_ref"] for r in sms.sent]).set_index("guest_ref")
    for r in sms.sent[:200]:
        m = min(max(f.loc[r["guest_ref"], "basket_margin"], 0.05), 0.9)
        assert m - r["offer"]["discount_pct"] / 100 >= floor - 1e-9
    gr = summary["results"]["local"]["guardrail"]
    assert gr["margin_pct"] is not None and gr["ok"]


def test_price_guests_respond_to_coupon_others_dont(funnel):
    summary, _ = funnel
    df = pd.DataFrame(cstore.run_guests(summary["run_id"]))
    t = df[df.arm == "treated"]
    price = t[t.true_reason == "price"].returned.mean()
    quality = t[t.true_reason.isin(["food_quality", "late_delivery", "moved_or_away"])].returned.mean()
    assert price > quality + 0.15


def test_measured_lift_recovers_true_lift(funnel):
    summary, _ = funnel
    t = summary["truth"]
    loc = summary["results"]["local"]
    assert loc["uplift_pp"] > 0 and t["true_uplift_pp"] > 0
    lo, hi = loc["uplift_ci95_pp"]
    se = (hi - lo) / (2 * 1.959963984540054)
    assert abs(loc["uplift_pp"] - t["true_uplift_pp"]) < 2.5 * se, (t, loc["uplift_ci95_pp"])  # 98.8% band


def test_report_text(funnel):
    summary, _ = funnel
    rep = report.build(summary["run_id"])
    assert rep["funnel"]["sms"] > 0 and rep["sample_messages"]
    txt = report.text(rep)
    assert "Win-back" in txt and "nazorat" in txt and "Isbot" in txt
    assert "+998" not in txt and "qo'ng'iroq" not in txt


def test_rerun_is_idempotent(funnel, sim):
    summary, _ = funnel
    again = run(FunnelParams(budget_uzs=1_000_000), channels={"sms": RecordingSms()}, log=lambda *_: None)
    assert again["run_id"] == summary["run_id"]
    # a rerun does not count as evidence for itself: the local control stays on
    assert again["control"]["rule"] == summary["control"]["rule"]
    assert again["control"]["treated"] == summary["control"]["treated"]


def test_frequency_cap_across_runs(funnel, sim):
    summary, sms = funnel
    other = RecordingSms()
    s2 = run(FunnelParams(budget_uzs=1_000_000, seed=8), channels={"sms": other}, log=lambda *_: None)
    assert s2["excluded"]["frequency_cap"] > 0
    assert not {r["guest_ref"] for r in sms.sent} & {r["guest_ref"] for r in other.sent}  # <= 1 SMS a week
    cstore.delete_run(s2["run_id"])


def test_neutral_truth_has_same_mix_for_both_segments(sim):
    from refill.analytics import models

    lapsed = find_lapsed(models.today())
    t = simtruth.assign(lapsed, mix="neutral").merge(lapsed[["guest_ref", "lapse_type", "last_order_bad"]])
    t = t[~t.last_order_bad]
    share = t.groupby("lapse_type").true_reason.apply(lambda s: (s == "moved_or_away").mean())
    assert abs(share["abrupt"] - share["fading"]) < 0.05
