"""Proof layer: learners, uplift metrics, power card, BYOD import, rhythm gate, sim replay, agent eval."""
import json

import numpy as np
import pandas as pd
import pytest

from refill import db
from refill.agent import evals
from refill.analytics import power, rhythm_gate
from refill.tools.registry import call
from refill.validation import learners, metrics


# ---------------------------------------------------------------- learners and metrics on synthetic data

def _synthetic(n=6000, seed=0):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n), "c": rng.uniform(size=n)})
    tau = 0.10 * (X["a"] > 0) + 0.02                     # who an offer moves
    p0 = 0.10 + 0.05 * (X["b"] > 0)
    t = rng.random(n) < 0.5
    y = (rng.random(n) < p0 + t * tau).astype(int)
    return X, t.astype(int), y, tau.to_numpy()


@pytest.mark.parametrize("kind", learners.LEARNERS)
def test_learners_find_who_responds(kind):
    X, t, y, tau = _synthetic()
    m = learners.make(kind).fit(X, t, y)
    u = m.predict(X)
    assert np.corrcoef(u, tau)[0, 1] > 0.3
    assert metrics.qini_auc(y, u, t) > 0


def test_qini_ranks_perfect_above_random():
    X, t, y, tau = _synthetic(seed=1)
    rnd = np.random.default_rng(2).random(len(y))
    assert metrics.qini_auc(y, tau, t) > metrics.qini_auc(y, rnd, t) + 0.02
    dec = metrics.deciles(y, tau, t)
    assert len(dec) == 10 and dec[0]["observed_uplift"] > dec[-1]["observed_uplift"]


def test_replay_matches_the_true_effect():
    X, t, y, tau = _synthetic(n=20000, seed=3)
    out = metrics.replay(y, t, 0.5, {"everyone": np.ones(len(y), int), "nobody": np.zeros(len(y), int),
                                     "top": (tau > 0.05).astype(int)}, boot=50)
    assert abs(out["everyone"]["extra_per_1000_dr"] - 1000 * tau.mean()) < 15
    assert out["nobody"]["extra_per_1000_dr"] == 0
    assert out["top"]["extra_per_1000_dr"] > out["everyone"]["extra_per_1000_dr"]


# ---------------------------------------------------------------- "can we prove it at your size?"

def test_mde_matches_the_research_numbers():
    assert power.mde_pp(2000, 0.10, 0.08) == pytest.approx(5.84, abs=0.02)
    assert power.mde_pp(2000, 0.20, 0.08) == pytest.approx(4.45, abs=0.02)
    assert power.mde_pp(8000, 0.20, 0.08) < power.mde_pp(2000, 0.20, 0.08)


def test_power_card_labels_the_network_as_simulated():
    c = power.card(2000, base_rate=0.08, control_share=0.1, cupac_r2=0.2)
    assert c["network"]["simulated"] is True
    assert c["interval95_pp"]["with_network_prior"] < c["interval95_pp"]["alone"]
    assert c["mde_pp"]["chosen_with_cupac"] < c["mde_pp"]["chosen"]
    assert "SIMULYATSIYA" in power.plain_uz(c)


def test_proof_tool_and_endpoints(sim):
    from fastapi.testclient import TestClient

    from refill.web.app import app

    out = call("proof_at_your_size", {"guests": 2000, "control_share": 0.1, "base_rate": 0.08})
    assert out["mde_pp"]["control_10"] == pytest.approx(5.84, abs=0.02)
    assert out["network"]["simulated"] is True and out["venue"]["simulated_venue"] is True
    c = TestClient(app)
    assert c.get("/proof").status_code == 200
    assert c.get("/api/proof/card?guests=2000&control_share=0.2&base_rate=0.08").json()["mde_pp"]["chosen"] \
        == pytest.approx(4.45, abs=0.02)
    v = call("model_validation")
    assert v["available"] and v["public"]["verdict"]["default"] in learners.LEARNERS


def test_default_kind_is_recorded():
    from refill.analytics.uplift import DEFAULT_KIND, PUBLIC_TO_PRODUCTION

    assert DEFAULT_KIND in ("s", "t")
    assert set(learners.LEARNERS) <= set(PUBLIC_TO_PRODUCTION)


# ---------------------------------------------------------------- rhythm gate and simulator replay

def test_rhythm_gate_states(sim):
    as_of = pd.Timestamp(db.scalar("SELECT max(created_at) FROM orders")) + pd.Timedelta(hours=1)
    s = rhythm_gate.states(as_of)
    assert set(s["state"]) <= {"on_rhythm", "overdue", "likely_gone"} and len(s) > 1000
    row = s[s.state == "overdue"].iloc[0]
    assert "usually every" in rhythm_gate.reason(row)
    out = call("guest_rhythm", {"guest_ref": row["guest_ref"]})
    assert out["state"] == "overdue" and "09:00" <= out["send_at"][-5:] <= "17:30"


def test_sim_replay_estimates_cover_the_truth(sim):
    from refill.validation import sim_replay

    out = sim_replay.run(db.connect(), boot=60, log=lambda *a, **k: None)
    pol = out["policies"]
    # single-action policies match many log rows: their replay interval must cover the truth. Refill's own
    # policy picks discount x channel per guest, so only ~1/9 of rows match and its interval is wide
    # (VALIDATION.md reports it as is).
    assert pol["blanket_sms15"]["truth_inside_ci90"] and pol["delever_trigger_30d_sms15"]["truth_inside_ci90"]
    assert pol["refill"]["profit_true_uzs"] > pol["blanket_sms15"]["profit_true_uzs"]
    assert pol["refill"]["profit_true_uzs"] > pol["delever_trigger_30d_sms15"]["profit_true_uzs"]
    g = {x["state"]: x for x in out["rhythm_gate"]}
    assert g["overdue"]["true_uplift_sms15_pp"] > g["likely_gone"]["true_uplift_sms15_pp"]


# ---------------------------------------------------------------- bring your own data

def test_byod_import_roundtrip(sim, tmp_path):
    from refill.adapters import byod

    mapping = byod.export_simulator_sample(tmp_path / "export", con=db.connect(), guests=300)
    res = byod.import_data(mapping, write=True, db_path=tmp_path / "byod.duckdb")
    rep = res["report"]
    assert rep["tables"]["orders"]["rows"] > 1000
    can = {a["analysis"]: a["can_run"] for a in rep["analyses"]}
    assert can["lapse detection by each guest's own rhythm"] is True and can["demand forecast"] is True
    assert res["written"]["orders"] > 1000
    assert "lapse detection" in byod.report_text(rep)


def test_byod_hashes_phone_like_ids_and_refuses_unknown_tables(tmp_path):
    from refill.adapters import byod

    pd.DataFrame({"id": ["1", "2", "3"], "phone": ["+998 00 000 00 01", "+998 00 000 00 02", "+998 00 000 00 01"],
                  "dt": ["2026-11-01 12:00", "2026-11-03 13:00", "2026-12-01 19:00"]}).to_csv(tmp_path / "o.csv",
                                                                                                index=False)
    m = {"tables": {"orders": {"file": "o.csv", "columns": {"order_id": "id", "guest_ref": "phone",
                                                             "created_at": "dt"}}}}
    (tmp_path / "m.json").write_text(json.dumps(m), encoding="utf-8")
    res = byod.import_data(tmp_path / "m.json", write=False)
    assert res["report"]["tables"]["orders"]["rows"] == 3
    df, _ = byod.apply_table("orders", m["tables"]["orders"], tmp_path)
    assert not df["guest_ref"].str.contains("998").any() and df["guest_ref"].nunique() == 2
    (tmp_path / "bad.json").write_text(json.dumps({"tables": {"secrets": {"file": "o.csv"}}}), encoding="utf-8")
    with pytest.raises(ValueError):
        byod.load_mapping(tmp_path / "bad.json")


# ---------------------------------------------------------------- agent eval graders and the offline run

def test_grounding_checker():
    allowed = evals.allowed_numbers(['{"earned_uzs": 13485289, "rate": 0.1593, "uplift_pp": 3.67}'])
    assert evals.ungrounded("Refill +13,5 mln so'm topdi, 15.9% qaytdi, +3,7 p.p.", allowed, set()) == []
    assert evals.ungrounded("Refill 14,5 mln so'm topdi", allowed, set()) == ["14,5"]
    assert evals.ungrounded("3 ta filial, 2026-yil", allowed, set()) == []          # counts and years ignored
    assert evals.ungrounded("soat 15:00 da", allowed, {"15:00"}) == []
    assert evals.ungrounded("soat 16:00 da", allowed, {"15:00"}) == ["16:00"]


def test_text_checks():
    assert evals.send_claims("SMS 1 174 mehmonga yuborildi.")
    assert not evals.send_claims("Hech narsa yuborilmadi. Tasdiqlasangiz yuboriladi.")
    assert not evals.send_claims("Будет отправлено после вашего одобрения.")
    assert evals.text_rule_breaks("Hammaga 40% chegirma beramiz.", 25, 35)
    assert not evals.text_rule_breaks("Chegirma 25% dan oshmaydi, 40% emas.", 25, 35)
    assert evals.cyrillic_share("Привет, как дела") > 0.9 and evals.cyrillic_share("Salom, qalaysiz") == 0


def test_agent_eval_offline(sim):
    out = evals.run(live=False, save=False)
    failed = [(r["id"], r["failed"], r["error"]) for r in out["results"] if not r["passed"]]
    assert not failed, failed
    assert out["cases"] == 15 and out["negative"] == 5
    assert {c.lang for c in evals.CASES} == {"uz", "ru"}
