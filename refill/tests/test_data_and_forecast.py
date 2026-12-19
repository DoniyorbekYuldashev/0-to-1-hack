import re

import numpy as np

from refill import db
from refill.analytics import capacity, forecast, models

PHONE = re.compile(r"\+?998\d{9}|\b9\d{8}\b")


def test_simulator_shape(sim):
    assert sim["guests"] == 18000
    assert sim["orders"] > 100_000
    assert db.scalar("SELECT count(*) FROM branches") == 3
    # money is integer so'm
    t = db.df("SELECT subtotal_uzs, discount_uzs, total_uzs FROM orders LIMIT 1000")
    assert all(str(t[c].dtype).startswith(("int", "Int")) for c in t.columns)
    # campaigns: two randomized tests, a blast promo without control, and a Refill campaign with control
    c = db.df("SELECT campaign_id, has_control FROM campaigns").set_index("campaign_id").has_control.to_dict()
    assert c["c_skuchaem"] is False or c["c_skuchaem"] == 0
    assert sum(bool(v) for v in c.values()) >= 3


def test_no_phone_numbers_anywhere(sim):
    for table in ("guests", "orders", "campaign_assignments", "outreach_events"):
        d = db.df(f"SELECT * FROM {table} LIMIT 5000")
        text = d.astype(str).to_csv()
        assert not PHONE.search(text), f"phone-like value in {table}"


def test_lunch_and_dinner_peaks(sim):
    h = db.df("SELECT hour(created_at) h, count(*) n FROM orders GROUP BY 1").set_index("h").n
    assert h.loc[12:14].mean() > 2 * h.loc[15:17].mean() * 0.6
    assert h.loc[19:21].mean() > h.loc[15:17].mean()
    assert h.loc[3:6].sum() < 0.02 * h.sum()


def test_forecast_accuracy(sim):
    fm = models.forecast_model()
    daily = [v for k, v in fm.wape.items() if k.endswith("_daily")]
    assert np.mean(daily) < 0.15, fm.wape
    assert fm.wape["all_hourly"] < 0.35


def test_quiet_and_peak_slots(sim):
    fm = models.forecast_model()
    fc = fm.predict(forecast.hourly_demand(), models.today().date(), days=2)
    caps = capacity.capacities()
    assert set(caps) == {"b_chilonzor", "b_yunusobod", "b_mirzo"}
    assert all(c["capacity"] > 0 for c in caps.values())
    s = capacity.slots(capacity.annotate(fc, caps))
    assert s["quiet"], "expected afternoon quiet slots"
    assert all(10 <= int(q["from"][:2]) < 24 for q in s["quiet"])
