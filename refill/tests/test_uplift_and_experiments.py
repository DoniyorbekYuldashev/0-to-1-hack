"""The model must recover the simulator's hidden (true) uplift within tolerance."""
from refill.analytics import experiments, models


def test_uplift_recovers_true_effect(sim):
    ev = models.evaluate()
    assert "error" not in ev
    assert ev["p0_mae"] < 0.09
    for a in ev["actions"]:
        if a["discount"] == 0 and a["channel"] == "push":
            continue  # tiny effect, nothing to recover
        # calls are ~3% of past treated guests (~125 per discount arm), so their uplift is the least identified
        tol = max(0.025 if a["channel"] == "call" else 0.015, 0.35 * a["true_mean"])
        assert abs(a["pred_mean"] - a["true_mean"]) <= tol, a
    sms15 = next(a for a in ev["actions"] if a["channel"] == "sms" and a["discount"] == 15)
    assert sms15["spearman"] >= 0.5, sms15
    # targeting: the top 20% by predicted uplift really have higher true uplift
    assert ev["targeting_lift"] >= 1.3, ev["targeting_lift"]


def test_uplift_shape_by_recency(sim):
    """True uplift peaks for 'sleeping' guests (weeks to months), not the freshest or the long lost."""
    rows = models.evaluate()["by_recency_sms15"]
    pred = [r["pred"] for r in rows]
    true = [r["true"] for r in rows]
    assert max(range(len(true)), key=true.__getitem__) not in (0, len(true) - 1)
    assert max(range(len(pred)), key=pred.__getitem__) not in (0, len(pred) - 1)


def test_targeted_campaign_measured_positive(sim):
    m = experiments.measure("c_refill_dec")
    assert m["net_effect_uzs"] > 0
    assert m["net_effect_ci_uzs"][0] > 0, m["net_effect_ci_uzs"]  # significant vs control
    assert m["uplift_ci_pp"][0] > 0


def test_blast_promo_wasted_discount(sim):
    m = experiments.measure("c_skuchaem")
    assert m["wasted_discount_uzs"] > 0
    assert 0 < m["would_have_returned_anyway"] < m["claimed_returns"]


def test_thompson_probabilities(sim):
    t = experiments.thompson_allocation()
    assert t["arms_discount_pct"] == [0, 10, 15, 20]
    assert abs(sum(t["p_best"]) - 1) < 0.02
    assert abs(sum(t["next_allocation"]) - 1) < 0.02


def test_refill_earned_counter(sim):
    e = experiments.refill_earned()
    assert e["earned_uzs"] > 0
    assert len(e["campaigns"]) >= 1
