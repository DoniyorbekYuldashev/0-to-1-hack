"""Problems to tackle (ranking math, order-data confirmation), the "we fixed it" loop and the emerging-problem alert."""
import os
import re
import tempfile
from datetime import date, datetime, timedelta

import pytest

os.environ.setdefault("QAYT_WINBACK_DB", os.path.join(tempfile.mkdtemp(prefix="qayt_wb_"), "winback.sqlite3"))

from qayt.config import TZ  # noqa: E402
from qayt.winback import fixloop, problems, report, simtruth, store  # noqa: E402
from qayt.winback.channels import FallbackCall, FallbackSms  # noqa: E402
from qayt.winback.funnel import FunnelParams, run  # noqa: E402
from qayt.winback.reasons import CONTROLLABLE  # noqa: E402


class RecordingSms(FallbackSms):
    def __init__(self):
        super().__init__()
        self.sent = []

    def send(self, req):
        self.sent.append(req)
        return super().send(req)


def ins(guest, reason, approx=None, **kw):
    return {"guest_ref": guest, "reason": reason, "details": {"approx_date": approx, **kw.pop("details", {})},
            "received_at": "2026-12-19T12:00:00+05:00", "origin": "funnel", "quote": "", **kw}


@pytest.fixture(scope="module")
def funnel(sim):
    return run(FunnelParams(budget_uzs=1_000_000), channels={"sms": FallbackSms(), "call": FallbackCall()},
               log=lambda *_: None)


# ---------------------------------------------------------------- ranking math

def test_wilson_matches_closed_form_and_bounds():
    lo, hi = problems.wilson(5, 10)
    assert lo == pytest.approx(0.2693, abs=1e-3) and hi == pytest.approx(0.7307, abs=1e-3)
    assert problems.wilson(0, 10)[0] == 0.0 and problems.wilson(10, 10)[1] == 1.0
    assert problems.wilson(0, 0) == (0.0, 0.0)
    w_small, w_big = problems.wilson(3, 10), problems.wilson(300, 1000)
    assert (w_big[1] - w_big[0]) < (w_small[1] - w_small[0])
    assert w_small[0] < 0.3 < w_small[1]


def test_rank_by_som_at_risk_and_p_first():
    data = ([ins(f"p{i}", "price") for i in range(10)] + [ins(f"l{i}", "late_delivery") for i in range(5)]
            + [ins(f"m{i}", "moved_or_away") for i in range(5)])
    values = {f"p{i}": 100_000 for i in range(10)} | {f"l{i}": 400_000 for i in range(5)} \
        | {f"m{i}": 50_000 for i in range(5)}
    out = problems.rank(data, n_lapsed=200, values=values)
    rows = {r["reason"]: r for r in out["rows"]}
    # so'm at risk = sum(values) x N_lapsed / N_answered
    assert rows["late_delivery"]["som_month"] == 5 * 400_000 * 200 // 20
    assert rows["price"]["som_month"] == 10 * 100_000 * 200 // 20
    assert [r["reason"] for r in out["rows"]] == ["late_delivery", "price"]       # ranked by so'm, not by count
    assert [r["rank"] for r in out["rows"]] == [1, 2]
    assert {r["reason"] for r in out["context"]} == {"moved_or_away"}             # context, not ranked
    assert rows["price"]["projected_guests"] == 100 and rows["price"]["share"] == 0.5
    lo, hi = rows["price"]["projected_ci90"]
    assert lo < 100 < hi
    for r in out["rows"]:
        lo, hi = r["som_month_ci90"]
        assert lo <= r["som_month"] <= hi
    assert sum(out["p_first"].values()) == pytest.approx(1.0, abs=0.01)
    assert set(out["p_first"]) == set(CONTROLLABLE)
    assert rows["late_delivery"]["p_first"] > rows["price"]["p_first"]
    assert problems.rank(data, 200, values) == out                                 # fixed seed: no page jitter


def test_rank_counts_each_guest_once_and_imputes_missing_values():
    data = [ins("a", "price"), dict(ins("a", "late_delivery"), received_at="2026-12-20T09:00:00+05:00"),
            ins("b", "price"), ins("c", "price")]
    out = problems.rank(data, n_lapsed=30, values={"b": 90_000, "c": 110_000})
    assert out["answered"] == 3 and out["values_imputed"] == 1
    reasons = {r["reason"]: r["count"] for r in out["rows"]}
    assert reasons == {"price": 2, "late_delivery": 1}                             # latest answer of guest "a"


def test_grounding_fields_kept_and_shown():
    kept = store.clean_insight({"reason": "price", "quote": "q", "quote_verified": False, "needs_check": True,
                                "keyword_reason": "late_delivery"})
    assert kept["quote_verified"] is False and kept["needs_check"] is True and kept["keyword_reason"] == "late_delivery"
    old = store.clean_insight({"reason": "price"})
    assert "quote_verified" not in old and "needs_check" not in old and "keyword_reason" not in old
    data = [ins("a", "price", keyword_reason="price"), ins("b", "price", keyword_reason="other", needs_check=True),
            ins("c", "late_delivery")]
    out = problems.rank(data, 30, {})
    assert out["agreement"] == 0.5 and out["agreement_n"] == 2
    assert {r["reason"]: r["needs_check"] for r in out["rows"]}["price"] == 1


def test_breakdown_needs_three_guests_and_shrinks_small_cells():
    data = ([ins(f"a{i}", "late_delivery", details={"branch": "A"}) for i in range(3)]
            + [ins(f"b{i}", "price", details={"branch": "B"}) for i in range(2)]
            + [ins(f"c{i}", "price") for i in range(15)])
    rows = problems.breakdown(data, "branch")
    assert [r["name"] for r in rows] == ["A"]                                      # B has 2 guests: hidden
    top = rows[0]["reasons"][0]
    assert top["reason"] == "late_delivery" and top["count"] == 3
    overall = 3 / 20
    assert overall < top["share_shrunk"] < 1.0                                     # pulled toward the overall share


# ---------------------------------------------------------------- confirmed by order data

def test_confirmed_by_orders_rule():
    flags = {"g1": {"late_or_cancel": True, "cancelled": False}, "g2": {"late_or_cancel": False, "cancelled": False},
             "g3": {"late_or_cancel": True, "cancelled": True}}
    assert problems.confirmed_by_orders(ins("g1", "late_delivery"), flags) is True
    assert problems.confirmed_by_orders(ins("g2", "late_delivery"), flags) is False
    assert problems.confirmed_by_orders(ins("g1", "wrong_or_missing_items"), flags) is False   # late is not wrong items
    assert problems.confirmed_by_orders(ins("g3", "wrong_or_missing_items"), flags) is True
    assert problems.confirmed_by_orders(ins("g1", "price"), flags) is None                    # cannot be checked
    assert problems.confirmed_by_orders(ins("zz", "late_delivery"), flags) is None            # no orders
    out = problems.rank([ins("g1", "late_delivery"), ins("g2", "late_delivery"), ins("g1x", "late_delivery")],
                        30, {}, flags, {"late_delivery": 0.1})
    row = out["rows"][0]
    assert (row["confirmed"], row["checkable"], row["chance_rate"]) == (1, 2, 0.1)


def test_order_flags_read_the_last_three_orders(sim):
    from qayt import db
    from qayt.winback.lapse import LATE_MINUTES

    d = db.df(f"""SELECT guest_ref, max(late) AS any_late FROM (
                    SELECT guest_ref, (coalesce(delivery_minutes, 0) >= {LATE_MINUTES} OR cancel_reason IS NOT NULL) AS late,
                           row_number() OVER (PARTITION BY guest_ref ORDER BY created_at DESC) AS rn FROM orders)
                  WHERE rn <= 3 GROUP BY 1 ORDER BY any_late DESC, guest_ref LIMIT 40""")
    refs = list(d.guest_ref)
    flags = problems.order_flags(refs)
    assert {g: f["late_or_cancel"] for g, f in flags.items()} == dict(zip(d.guest_ref, d.any_late.astype(bool)))
    assert d.any_late.any()
    chance = problems.chance_rates()
    assert 0 <= chance["wrong_or_missing_items"] <= chance["late_delivery"] <= 1
    vals = problems.guest_values(refs[:5])
    assert vals and all(v > 0 for v in vals.values())


def test_report_has_problems_alert_and_fix_lines(funnel):
    rep = report.build()
    pr = rep["problems"]
    assert pr["rows"] and pr["n_lapsed"] == funnel["lapsed"]["total"]
    assert pr["order_data"] == "simulator" and pr["values_known"] > 0
    assert [r["som_month"] for r in pr["rows"]] == sorted((r["som_month"] for r in pr["rows"]), reverse=True)
    assert all(r["reason"] in CONTROLLABLE for r in pr["rows"])
    txt = report.text(rep)
    assert "Hal qilish kerak" in txt and "so'm/oy" in txt


# ---------------------------------------------------------------- emerging problems

def test_emerging_alert_rule():
    ref = date(2026, 12, 5)
    day = lambda k: (ref - timedelta(days=k)).isoformat()  # noqa: E731
    spike = ([ins(f"a{i}", "late_delivery", day(i)) for i in range(4)] + [ins("b0", "late_delivery", day(20))]
             + [ins(f"u{i}", "late_delivery") for i in range(10)])                 # undated: ignored
    out = problems.emerging(spike, ref=ref)
    assert [a["reason"] for a in out["alerts"]] == ["late_delivery"]
    assert out["alerts"][0]["recent"] == 4 and out["alerts"][0]["base"] == 1 and out["undated"] == 10
    few = [ins(f"a{i}", "price", day(i)) for i in range(2)]                        # n < 3: never an alert
    assert problems.emerging(few, ref=ref)["alerts"] == []
    steady = ([ins(f"a{i}", "price", day(i)) for i in range(4)]
              + [ins(f"b{i}", "price", day(7 + i)) for i in range(16)])            # same rate as before
    assert problems.emerging(steady, ref=ref)["alerts"] == []
    assert problems.emerging([ins("x", "price", "2026-11")], ref=ref)["dated"] == 1   # YYYY-MM counts mid-month


def test_seed_spike_shows_in_report(funnel):
    before = {a["reason"] for a in report.build()["emerging"]["alerts"]}
    assert "courier_behaviour" not in before
    ids = problems.seed_spike("courier_behaviour", 5)
    assert len(ids) == 5
    rep = report.build()
    assert "courier_behaviour" in {a["reason"] for a in rep["emerging"]["alerts"]}
    assert "Yangi muammo" in report.text(rep)


# ---------------------------------------------------------------- "we fixed it" loop

def test_arm_split_is_deterministic_and_40_40_20():
    refs = [f"g_{i:06d}" for i in range(6000)]
    arms = [fixloop.arm_for("late_delivery", g) for g in refs]
    assert arms == [fixloop.arm_for("late_delivery", g) for g in refs]
    for arm, share in fixloop.ARMS:
        assert arms.count(arm) / len(arms) == pytest.approx(share, abs=0.025)
    # a different problem reshuffles (a guest is not always in the holdout)
    other = [fixloop.arm_for("price", g) for g in refs]
    assert sum(a != b for a, b in zip(arms, other)) > 1000


def test_send_slot_respects_quiet_hours():
    at = lambda h, m=0: datetime(2026, 12, 20, h, m, tzinfo=TZ)  # noqa: E731
    assert fixloop.next_slot(at(12)) == at(12)
    assert fixloop.next_slot(at(7)) == at(9, 30)
    assert fixloop.next_slot(at(18)) == at(9, 30) + timedelta(days=1)
    assert fixloop.next_slot(at(23, 59)) == at(9, 30) + timedelta(days=1)


def test_note_is_required_and_never_carries_a_phone():
    with pytest.raises(ValueError):
        fixloop.mark_fixed("late_delivery", "   ", profiles={}, brand="X", restaurant_id="r")
    with pytest.raises(ValueError):
        fixloop.mark_fixed("not_a_reason", "fixed", profiles={}, brand="X", restaurant_id="r")
    note = fixloop.clean_note("Ikkinchi kuryer qo'shildi, savol bo'lsa +998 00 123 45 67, narx 25 000 so'm, 2026-12-20 dan")
    assert "123" not in note and "+998" not in note and "25 000" in note and "2026-12-20" in note
    assert len(fixloop.clean_note("x" * 300)) == fixloop.NOTE_MAX


def test_fix_and_tell_model_is_modest_and_only_for_the_named_problem():
    args = {"discount_pct": 15, "price_sens": 0.5, "p0": 0.03}
    a = simtruth.p_return_fix("late_delivery", "late_delivery", "A", **args)
    b = simtruth.p_return_fix("late_delivery", "late_delivery", "B", **args)
    c = simtruth.p_return_fix("late_delivery", "late_delivery", "C", **args)
    assert c < b < a < b + 0.15
    assert simtruth.p_return_fix("late_delivery", "price", "A", **args) == \
        simtruth.p_return_fix("late_delivery", "price", "B", **args)                # fix did not touch their reason
    assert simtruth.p_return_fix("moved_or_away", "moved_or_away", "A", **args) == \
        simtruth.p_return_fix("moved_or_away", "moved_or_away", "B", **args)        # moving away: no fix helps


def test_mark_fixed_splits_respects_consent_and_sends_dry_run_in_hours(funnel):
    rep = report.build()
    reason = max(rep["problems"]["rows"], key=lambda r: r["count"])["reason"]
    guests = sorted({i["guest_ref"] for i in store.insights(rep["run_id"]) if i["reason"] == reason
                     and i.get("source") != "sim_spike"})
    assert len(guests) >= 3
    profiles = {g: {"language": "uz_latn", "consent_sms": True, "opted_out_sms": False} for g in guests}
    profiles[guests[0]]["consent_sms"] = False
    profiles[guests[1]]["opted_out_sms"] = True
    note = "Oshxonaga yangi oshpaz keldi"
    preview = fixloop.mark_fixed(reason, note, profiles=profiles)
    assert preview["sent"] is False and preview["guests"] == len(guests) - 2
    assert preview["excluded"]["no_sms_consent_or_opted_out"] == 2
    assert note in preview["samples"]["uz_latn"]["A"] and note not in preview["samples"]["uz_latn"]["B"]

    sms = RecordingSms()
    out = fixloop.mark_fixed(reason, note, profiles=profiles, send=True, channels={"sms": sms})
    assert out["sent"] and out["dry_run"] is True
    expected = {g: fixloop.arm_for(reason, g) for g in guests[2:]}
    assert {r["guest_ref"]: r["arm"] for r in out["rows"]} == expected
    assert {r["guest_ref"] for r in sms.sent} == {g for g, a in expected.items() if a != "C"}   # holdout gets nothing
    assert guests[0] not in {r["guest_ref"] for r in sms.sent} and guests[1] not in {r["guest_ref"] for r in sms.sent}
    for r in sms.sent:
        assert r["dry_run"] is True and r["variant"] in ("A", "B") and r["consent"]["sms"] is True
        at = datetime.fromisoformat(r["send_at"])
        assert 9 <= at.hour < 18 and r["simulate"]["now"] == r["send_at"]
        assert not re.search(r"\d{7,}", r["message"].replace(" ", ""))             # no phone-like digit runs
        assert (note in r["message"]) == (r["variant"] == "A")
    res = out["results"]
    assert res["simulated"] and set(res["per_arm"]) == {"A", "B", "C"}
    assert sum(v["n"] for v in res["per_arm"].values()) == len(expected)
    saved = store.fixes()[0]
    assert saved["reason"] == reason and saved["note"] == note and saved["results"]["per_arm"]
    rep2 = report.build()
    assert {r["reason"]: r.get("fixed") for r in rep2["problems"]["rows"]}[reason]
    assert rep2["fixes"][0]["fix_id"] == out["fix_id"]


def test_fix_api_previews_and_needs_a_note(funnel):
    from fastapi.testclient import TestClient

    from qayt.web.app import app

    c = TestClient(app, client=("127.0.0.1", 5000))
    reason = report.build()["problems"]["rows"][0]["reason"]
    r = c.post("/api/winback/fix", json={"reason": reason, "note": "Yangi kuryerlar", "send": False})
    assert r.status_code == 200 and r.json()["sent"] is False and r.json()["dry_run"] is True
    assert c.post("/api/winback/fix", json={"reason": reason, "note": ""}).status_code == 400


def test_theme_pass_is_optional_and_keeps_only_known_guests(monkeypatch, tmp_path):
    from types import SimpleNamespace

    data = [ins("a", "other", details={"note": "ta'mi o'zgardi"}), ins("b", "other", details={"note": "porsiya kichik"}),
            ins("c", "price")]
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path))
    skipped = problems.themes(data)
    assert skipped["skipped"] is True and skipped["themes"] == []

    class FakeAgent:
        model = "fake"

        def _create(self, messages, tools, system, effort, max_tokens=0):
            assert "a" in messages[0]["content"] and "price" not in messages[0]["content"]
            text = '{"themes": [{"theme_uz": "Ta\'m va porsiya", "count": 9, "refs": ["a", "b", "zz"]}]}'
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])

    out = problems.themes(data, agent=FakeAgent())
    assert out["themes"] == [{"theme_uz": "Ta'm va porsiya", "count": 2, "refs": ["a", "b"]}]


def test_other_is_context_not_a_ranked_problem():
    from qayt.winback.problems import rank
    from qayt.winback.reasons import CONTEXT

    data = [ins(f"o{k}", "other") for k in range(6)] + [ins("p1", "price"), ins("p2", "price")]
    out = rank(data, n_lapsed=100)
    assert "other" in CONTEXT and all(r["reason"] != "other" for r in out["rows"])
    assert any(r["reason"] == "other" for r in out["context"])
    assert "other" not in out["p_first"]
