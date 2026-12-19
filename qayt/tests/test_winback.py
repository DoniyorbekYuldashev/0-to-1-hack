"""Win-back funnel on the test simulator: lapse detection, budget, control group, interviews, proof, report."""
import os
import tempfile
from collections import Counter

import pandas as pd
import pytest

os.environ.setdefault("QAYT_WINBACK_DB", os.path.join(tempfile.mkdtemp(prefix="qayt_wb_"), "winback.sqlite3"))

from qayt.winback import report, simtruth, store  # noqa: E402
from qayt.winback.channels import FallbackCall, FallbackSms  # noqa: E402
from qayt.winback.funnel import FunnelParams, run  # noqa: E402
from qayt.winback.lapse import find_lapsed, rhythm  # noqa: E402
from qayt.winback.reasons import REASONS  # noqa: E402


class RecordingSms(FallbackSms):
    def __init__(self):
        super().__init__()
        self.sent = []

    def send(self, req):
        self.sent.append(req)
        return super().send(req)


class RecordingCall(FallbackCall):
    def __init__(self):
        super().__init__()
        self.sent = []

    def send(self, req):
        self.sent.append(req)
        return super().send(req)


@pytest.fixture(scope="module")
def funnel(sim):
    sms, call = RecordingSms(), RecordingCall()
    summary = run(FunnelParams(budget_uzs=1_000_000), channels={"sms": sms, "call": call}, log=lambda *_: None)
    return summary, sms, call


def test_rhythm_uses_each_guests_own_gap(sim):
    from qayt.analytics import models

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
    from qayt.analytics import models

    lapsed = find_lapsed(models.today())
    fad = lapsed[lapsed.lapse_type == "fading"]
    abr = lapsed[lapsed.lapse_type == "abrupt"]
    assert fad.recent_gap_ratio.median() > abr.recent_gap_ratio.median()


def test_wave1_budget_control_and_unique_codes(funnel):
    summary, sms, _ = funnel
    w1 = summary["wave1"]
    sent = [r for r in sms.sent]
    assert sent and all(r["variant"] == "A" and r["channel"] == "sms" for r in sent)
    assert all(r["dry_run"] is True for r in sent)
    codes = [r["offer"]["promo_code"] for r in sent]
    assert len(set(codes)) == len(codes)
    assert all(r["consent"]["sms"] for r in sent)
    assert w1["planned_spend_uzs"] <= w1["budget_uzs"]
    res = w1["results"]["all"]
    assert res["control"] > 0.12 * (res["treated"] + res["control"])  # ~20% control held out, never sent
    assert set(Counter(r["offer"]["discount_pct"] for r in sent)) <= {10, 15, 20}
    # messages carry the guest's own code and never a phone number
    assert all(r["offer"]["promo_code"] in r["message"] and "+998" not in r["message"] for r in sent)


def test_margin_floor_respected(funnel, sim):
    from qayt import db

    summary, sms, _ = funnel
    floor = float(db.scalar("SELECT margin_floor_pct FROM restaurants"))
    guests = {g["guest_ref"]: g for g in store.run_guests(summary["run_id"])}
    from qayt.analytics import models
    from qayt.analytics.guests import guest_features

    f = guest_features(models.today(), guest_refs=[r["guest_ref"] for r in sms.sent]).set_index("guest_ref")
    for r in sms.sent[:200]:
        m = min(max(f.loc[r["guest_ref"], "basket_margin"], 0.05), 0.9)
        assert m - r["offer"]["discount_pct"] / 100 >= floor - 1e-9
    assert guests


def test_price_guests_respond_to_coupon_others_dont(funnel):
    summary, _, _ = funnel
    rows = store.run_guests(summary["run_id"])
    df = pd.DataFrame(rows)
    t = df[df.arm1 == "sms"]
    price = t[t.true_reason == "price"].returned.mean()
    quality = t[t.true_reason.isin(["food_quality", "late_delivery", "moved_or_away"])].returned.mean()
    assert price > quality + 0.15


def test_wave2_interviews_only_non_responders_with_consent(funnel):
    summary, _, call = funnel
    rows = {g["guest_ref"]: g for g in store.run_guests(summary["run_id"])}
    assert call.sent, "no interview calls were placed"
    for r in call.sent:
        g = rows[r["guest_ref"]]
        assert r["purpose"] == "interview" and r["offer"] is None
        assert g["arm1"] == "sms" and not g["returned"] and g["consent_call"]
        assert r["simulate"]["reason"] == g["true_reason"]  # dry-run only: the hidden truth drives the answers
    # ranked by past value; holdout exists and is never called
    called_refs = {r["guest_ref"] for r in call.sent}
    hold = [g for g in rows.values() if g.get("arm2") == "holdout"]
    assert not called_refs & {g["guest_ref"] for g in hold}
    spends = [rows[r["guest_ref"]]["spend_total"] for r in call.sent]
    assert spends == sorted(spends, reverse=True)
    w2 = summary["wave2"]
    assert w2["call_cost_uzs"] <= summary["params"]["budget_uzs"]


def test_report_recovers_true_reason_mix(funnel):
    summary, _, _ = funnel
    proof = summary["proof"]
    assert proof and proof["interviews"] >= 15
    assert proof["mix_overlap"] >= 0.75
    assert set(proof["recovered_mix"]) <= set(REASONS)


def test_report_text_and_callbacks(funnel):
    summary, _, _ = funnel
    rep = report.build(summary["run_id"])
    assert rep["top_reasons"] and rep["funnel"]["sms"] > 0
    txt = report.text(rep)
    assert "Nega mehmonlar ketdi" in txt and "Voronka" in txt and "Isbot" in txt
    assert "+998" not in txt
    assert all(c["guest_ref"].startswith("g_") for c in rep["callbacks"] if c["origin"] == "funnel")


def test_live_insight_scrubbed_and_listed(funnel):
    summary, _, _ = funnel
    store.add_insight({"reason": "late_delivery", "details": {"dish": "Osh", "branch": "Chilonzor", "note": "cold"},
                       "sentiment": "negative", "summary": "Ovqat sovuq keldi",
                       "quote": "Ovqat sovuq keldi, raqamim +998 00 123 45 67", "wants_callback": True,
                       "source": "keywords"},
                      guest_ref="demo-abc", origin="live", request_id="demo-req-1", campaign_id="wb-demo")
    rep = report.build(summary["run_id"])
    assert rep["live"] and rep["live"][0]["guest_ref"] == "demo-abc"
    assert "123 45" not in rep["live"][0]["quote"]
    assert any(c["guest_ref"] == "demo-abc" for c in rep["callbacks"])
    assert "jonli" in report.text(rep)


def test_rerun_is_idempotent(funnel, sim):
    summary, _, _ = funnel
    again = run(FunnelParams(budget_uzs=1_000_000), channels={"sms": RecordingSms(), "call": RecordingCall()},
                log=lambda *_: None)
    assert again["run_id"] == summary["run_id"]
    assert again["wave1"]["results"]["all"]["treated"] == summary["wave1"]["results"]["all"]["treated"]


def test_neutral_truth_has_same_mix_for_both_segments(sim):
    from qayt.analytics import models

    lapsed = find_lapsed(models.today())
    t = simtruth.assign(lapsed, mix="neutral").merge(lapsed[["guest_ref", "lapse_type", "last_order_bad"]])
    t = t[~t.last_order_bad]
    share = t.groupby("lapse_type").true_reason.apply(lambda s: (s == "moved_or_away").mean())
    assert abs(share["abrupt"] - share["fading"]) < 0.05
