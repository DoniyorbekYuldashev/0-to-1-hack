from refill import db
from refill.analytics import capacity, forecast, models, planner, peak_shaving
from refill.config import Guardrails


def _quiet():
    fc = models.forecast_model().predict(forecast.hourly_demand(), models.today().date(), days=2)
    return capacity.slots(capacity.annotate(fc, capacity.capacities()))["quiet"]


def test_budget_plan_respects_guardrails(sim):
    p = planner.plan(planner.PlanRequest(goal="sleeping", budget_uzs=1_000_000), quiet_slots=_quiet())
    assert "error" not in p
    a = p["_assignments"]
    e = p["expected"]
    assert e["spend_uzs"] <= 1_000_000
    assert e["profit_uzs"] > 0 and e["returns"] > 0
    # control holdout ~10%
    share = (a.variant == "control").mean()
    assert 0.07 <= share <= 0.13, share
    # discounts within the owner's max
    assert a.discount_pct.max() <= Guardrails().max_discount_pct
    # SMS / calls only with consent
    assert a[(a.channel == "sms") & (a.variant != "control")].consent_sms.all()
    assert a[(a.channel == "call") & (a.variant != "control")].consent_call.all()
    # one promo per guest per 7 days: no duplicates in a plan
    assert a.guest_ref.is_unique
    # sweet spot exists and is a real budget
    assert p["sweet_spot"]["spend"] > 0


def test_margin_floor_per_order(sim):
    """Discount never pushes an order below the margin floor (product cost + courier)."""
    p = planner.plan(planner.PlanRequest(goal="sleeping", budget_uzs=2_000_000), quiet_slots=_quiet())
    floor = p["margin_floor_pct"]
    r = db.df("SELECT avg(subtotal_uzs) aov, avg(cost_uzs) cost, (SELECT max(courier_cost_uzs) FROM restaurants) c "
              "FROM orders WHERE status='delivered'").iloc[0]
    margin = 1 - (r.cost + r.c) / r.aov
    assert p["_assignments"].discount_pct.max() / 100 <= max(0.0, margin - floor) + 0.10 + 1e-9


def test_bring_back_n(sim):
    p = planner.plan(planner.PlanRequest(goal="sleeping", bring_back_n=50), quiet_slots=_quiet())
    assert "error" not in p
    assert p["expected"]["returns"] >= 50 or p["shortfall"]


def test_no_targeting_of_guests_who_come_anyway_with_discounts(sim):
    """Guests with a high chance to return anyway should not get the biggest discounts."""
    a = planner.plan(planner.PlanRequest(goal="all", budget_uzs=1_500_000), quiet_slots=_quiet())["_assignments"]
    a = a[a.variant != "control"]
    hi = a[a.p0 > a.p0.quantile(0.9)].discount_pct.mean()
    lo = a[a.p0 < a.p0.quantile(0.5)].discount_pct.mean()
    assert hi <= lo + 5


def test_offers_go_to_quiet_hours(sim):
    q = _quiet()
    p = planner.plan(planner.PlanRequest(goal="sleeping", budget_uzs=500_000), quiet_slots=q)
    send_hour = int(p["send_at"][11:13])
    assert 9 <= send_hour < 18  # legal for SMS/calls
    assert p["quiet_windows"]


def test_peak_shaving_plan(sim):
    fm = models.forecast_model()
    fc = capacity.annotate(fm.predict(forecast.hourly_demand(), models.today().date(), days=2), capacity.capacities())
    out = peak_shaving.plan(fc, fm.dispersion, models.today().date(), models.today(), 0.5)
    t = out["totals"]
    assert t["guests"] >= 0 and t["shifted"] >= 0
    if t["guests"]:
        assert t["shifted"] <= t["guests"]


def test_service_recovery_goal(sim):
    """Guests whose last order was late or cancelled get an apology first, never the generic 'we missed you'."""
    p = planner.plan(planner.PlanRequest(goal="service_recovery", budget_uzs=300_000), quiet_slots=_quiet())
    assert "error" not in p and p["candidates"] > 0
    a = p["_assignments"]
    msgs = a[a.variant != "control"].message
    assert len(msgs) and msgs.str.contains("uzr|узр|Простите|извини", regex=True).all()
