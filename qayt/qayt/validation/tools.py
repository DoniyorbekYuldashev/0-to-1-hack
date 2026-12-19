"""Agent / MCP / REST tools of the proof layer (registered on import by tools/core.py)."""
from __future__ import annotations

from ..tools.registry import tool


@tool("proof_at_your_size",
      "'Can we prove it at your size?' card: the smallest return lift (percentage points) this venue's control group "
      "can detect for a campaign, with a 10% vs 20% control, with CUPAC, and with a prior from similar venues (the "
      "network is SIMULATED until Delever shares results). Defaults: the latest win-back run's size and base rate.",
      {"guests": {"type": "integer", "minimum": 20, "description": "guests in the test (contacted + control)"},
       "control_share": {"type": "number", "minimum": 0.05, "maximum": 0.5},
       "base_rate": {"type": "number", "minimum": 0.001, "maximum": 0.9,
                     "description": "7-day return rate without an offer"}})
def proof_at_your_size(guests: int | None = None, control_share: float | None = None,
                       base_rate: float | None = None) -> dict:
    from .proof import venue_card

    c = venue_card(guests=guests, control_share=control_share, base_rate=base_rate)
    if "network" in c:
        c["network"] = {k: v for k, v in c["network"].items() if k != "truth_used_to_simulate"}
    return c


@tool("model_validation",
      "How well Refill's uplift model holds up out of sample: held-out Qini of S/T/X/DR learners on real randomized "
      "campaigns (Hillstrom e-mail, X5 and Lenta retail, Criteo ads), extra responses per 1,000 sends of targeted vs "
      "blanket offers, which learner is the default and why; plus the simulator replay of Refill vs a 30-day trigger vs "
      "blanket 15% next to the simulator's truth.")
def model_validation() -> dict:
    from . import report

    pub, sim = report.load("public"), report.load("sim")
    out: dict = {"available": bool(pub or sim)}
    if pub:
        d_out = []
        dflt = pub.get("verdict", {}).get("default", "s")
        for d in pub.get("datasets", []):
            r = d.get("replay", {})
            d_out.append({"dataset": d["dataset"], "title": d["title"], "treatment": d["treatment"],
                          "outcome": d["outcome"], "rows": d["rows"], "ate_pp": d["test_ate_pp"],
                          "qini_test": {k: v["qini_test"] for k, v in d["learners"].items()},
                          "qini_train": {k: v["qini_train"] for k, v in d["learners"].items()},
                          "extra_per_1000_sends": {"targeted_top30": r.get(f"top30_{dflt}", {}).get("extra_per_1000_dr"),
                                                   "everyone": r.get("everyone", {}).get("extra_per_1000_dr")}})
        out["public"] = {"generated_at": pub.get("generated_at"), "verdict": pub.get("verdict"), "datasets": d_out,
                         "split": pub.get("split")}
    if sim:
        out["simulator"] = {"train": sim.get("train"), "test": sim.get("test"),
                            "policies": {k: {kk: v[kk] for kk in ("label", "sends", "extra_true", "extra_dr",
                                                                    "extra_dr_ci90", "profit_true_uzs")}
                                         for k, v in sim.get("policies", {}).items()},
                            "rhythm_gate": sim.get("rhythm_gate"), "label": "SIMULATED restaurant"}
    return out


@tool("guest_rhythm",
      "One guest's own order rhythm: usual gap, days silent, overdue ratio, state (on_rhythm / overdue / "
      "likely_gone) and when an offer would be sent (inside 09:00-18:00).",
      {"guest_ref": {"type": "string"}}, ["guest_ref"])
def guest_rhythm(guest_ref: str) -> dict:
    from ..analytics import models, rhythm_gate

    s = rhythm_gate.states(models.today(), [guest_ref])
    if s.empty:
        return {"error": "unknown guest"}
    row = s.iloc[0]
    return {"guest_ref": guest_ref, "gap_days": round(float(row.gap_days), 1),
            "recency_days": int(row.recency_days), "overdue_x": round(float(row.overdue_x), 2),
            "state": row.state, "send_at": row.send_at, "reason": rhythm_gate.reason(row)}
