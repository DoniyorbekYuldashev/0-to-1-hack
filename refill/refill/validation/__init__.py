"""Proof layer: checks Refill's analytics on data it was not built on.

- `public_data`: real randomized campaigns (Hillstrom e-mail, X5 RetailHero, Lenta, Criteo), downloaded from their
  official hosts into var/public_data/ (never in git), checked against published MD5 hashes, read as untrusted CSV.
- `learners`: S-learner (Refill's), T-learner, X-learner, DR-learner on one binary treatment.
- `metrics`: Qini / AUUC, uplift by decile, cost curve, off-policy replay (IPS, SNIPS, DR) with bootstrap CIs.
- `run`: `uv run refill validate` (writes var/validation/results.json, the dashboard chart and VALIDATION.md numbers).
- `sim_replay`: the same replay on the simulator with a time split, next to the simulator's hidden truth.
- `rhythm_gate`, `power` (in analytics): who/when gate and the "Can we prove it at your size?" card.
"""
