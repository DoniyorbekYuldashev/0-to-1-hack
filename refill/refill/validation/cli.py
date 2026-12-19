"""CLI commands of the proof layer, registered into `refill` by cli.py: validate, import-data, agent-eval."""
from __future__ import annotations

import json


def add_commands(sub) -> dict:
    v = sub.add_parser("validate", help="prove the analytics: real randomized campaigns (out of sample), simulator "
                                        "replay vs truth, order-log backtest; writes VALIDATION.md tables + chart")
    v.add_argument("--download", action="store_true", help="download missing public datasets (size + MD5 checked)")
    v.add_argument("--datasets", default="", help="comma list: hillstrom,x5,lenta,criteo (default: all present)")
    v.add_argument("--max-mb", type=float, default=700, help="refuse any single download above this size")
    v.add_argument("--no-x5-purchases", action="store_true", help="X5 without the purchase-history features")
    v.add_argument("--public-only", action="store_true")
    v.add_argument("--sim-only", action="store_true")
    v.add_argument("--quick", action="store_true", help="Hillstrom + simulator only (~1 min)")
    v.add_argument("--seed", type=int, default=7, help="simulator seed for the replay database")
    v.add_argument("--orders", metavar="MAPPING_JSON", help="order-log backtest on a BYOD export instead of the "
                                                            "simulator (see refill/adapters/byod.py)")
    v.add_argument("--json", action="store_true")

    i = sub.add_parser("import-data", help="bring your own data: CSV/Parquet + column mapping -> canonical tables "
                                           "+ validation report")
    i.add_argument("--mapping", help="mapping JSON (example: refill/adapters/byod_mapping.example.json)")
    i.add_argument("--check", action="store_true", help="report only, write nothing")
    i.add_argument("--db", help="target DuckDB file (default var/refill_csv.duckdb)")
    i.add_argument("--sample-export", metavar="DIR", help="write a sample export + mapping from the simulator")

    a = sub.add_parser("agent-eval", help="owner-question eval set for the agent (offline fake client by default)")
    a.add_argument("--live", action="store_true", help="call Claude (needs `ant auth login` or ANTHROPIC_API_KEY)")
    a.add_argument("--only", default="", help="comma list of case ids")
    a.add_argument("--json", action="store_true")
    return {"validate": validate, "import-data": import_data, "agent-eval": agent_eval}


def validate(args) -> int:
    from .. import db
    from . import order_log, report, run, sim_replay

    public = sim = orders = None
    if not args.sim_only:
        names = ["hillstrom"] if args.quick else [d for d in args.datasets.split(",") if d] or None
        print("== Real randomized campaigns (fit on 70%, judged on the held-out 30%)")
        public = run.run(names, download=args.download, max_mb=args.max_mb,
                         x5_purchases=not args.no_x5_purchases)
        public = _decide_default(public)
        full = not args.quick and not args.datasets  # a partial run never replaces the full results / snapshot
        report.save("public" if full else "public_partial", public, snapshot=full)
        if not full:
            print("(partial run: saved to var/validation/public_partial.json; VALIDATION.md keeps the full run)")
            public = None
    if not args.public_only:
        print("\n== Simulator: time-split replay next to the hidden truth (separate database)")
        con = db.connect(sim_replay.build_sim_db(args.seed))
        sim = sim_replay.run(con)
        report.save("sim", sim)
        print("\n== Order-log backtest: lapse detection and forecast on the log's own future")
        if args.orders:
            from ..adapters import byod
            from ..config import VAR_DIR

            path = VAR_DIR / "validation" / "orders_import.duckdb"
            res = byod.import_data(args.orders, write=True, db_path=path)
            print(byod.report_text(res["report"]))
            orders = order_log.run(db.connect(path), label="your order export")
        else:
            orders = order_log.run(con, label="simulator (no public food-delivery log reachable without sign-in)")
        report.save("order_log", orders)
    public = public or report.load("public")
    sim = sim or report.load("sim")
    orders = orders or report.load("order_log")
    report.update_doc(public, sim, orders)
    print("\n" + _summary(public, sim))
    print(f"\nwrote {report.CHART.name}, VALIDATION.md tables, var/validation/*.json")
    if args.json:
        print(json.dumps({"public": public and public.get("verdict"), "sim": sim and sim.get("policies")},
                         ensure_ascii=False, indent=1, default=str))
    return 0


def _decide_default(public: dict) -> dict:
    """Record which learner Refill uses by default after this check and why (see analytics/uplift.py)."""
    from ..analytics.uplift import DEFAULT_KIND, PUBLIC_TO_PRODUCTION

    v = public.get("verdict")
    if not v:
        return public
    v["default"] = v["winner"]
    v["production_kind"] = PUBLIC_TO_PRODUCTION.get(v["winner"], "s")
    v["production_default_in_code"] = DEFAULT_KIND
    return public


def _summary(public, sim) -> str:
    lines = []
    if public and public.get("verdict"):
        v = public["verdict"]
        lines.append(f"Out-of-sample winner: {v['winner']} (mean rank {v['mean_rank']}); default now "
                     f"{v.get('default')} -> production kind '{v.get('production_kind')}'")
        for x in v.get("s_learner_lost_clearly_on", []):
            lines.append(f"  S-learner lost clearly on {x['dataset']}: Qini {x['s_qini']} vs {x['best']} {x['best_qini']}")
    if sim and "policies" in sim:
        p = sim["policies"]
        lines.append("Simulator (truth): " + ", ".join(f"{k} {v['profit_true_uzs'] / 1e6:.1f}M so'm" for k, v in p.items()
                                                       if k in ("refill", "delever_trigger_30d_sms15", "blanket_sms15")))
    return "\n".join(lines)


def import_data(args) -> int:
    from ..adapters import byod

    if args.sample_export:
        from .. import db

        p = byod.export_simulator_sample(args.sample_export, con=db.connect())
        print(f"sample export + mapping written: {p}")
        if not args.mapping:
            args.mapping = str(p)
    if not args.mapping:
        print("give --mapping MAPPING_JSON (example: refill/adapters/byod_mapping.example.json)")
        return 2
    res = byod.import_data(args.mapping, write=not args.check, db_path=args.db)
    print(byod.report_text(res["report"]))
    if res.get("written"):
        print(f"\nwritten to {res['db']}: {res['written']}\nnext: {res['next']}")
    return 0


def agent_eval(args) -> int:
    """Runs in a child process with its own folder (var/agent_eval): own simulator DB, plans and approvals,
    and no Telegram / SMS / call endpoints, so the eval never touches var/refill.duckdb or a real guest."""
    import os
    import subprocess
    import sys

    if not os.environ.get("REFILL_EVAL_CHILD"):
        from ..config import VAR_DIR

        env = dict(os.environ, REFILL_EVAL_CHILD="1", REFILL_VAR_DIR=str(VAR_DIR / "agent_eval"),
                   REFILL_SOURCE="simulator", REFILL_DRY_RUN="1", PYTHONIOENCODING="utf-8")
        for k in ("REFILL_DB", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID", "GUEST_TELEGRAM_BOT_TOKEN",
                  "REFILL_SMS_URL", "REFILL_CALL_URL"):
            env[k] = ""  # empty wins over .env (load_dotenv does not override) and reads as unset
        argv = ["agent-eval"] + (["--live"] if args.live else []) + (["--only", args.only] if args.only else []) \
            + (["--json"] if args.json else [])
        code = "import sys; from refill.cli import main; sys.exit(main(sys.argv[1:]))"
        return subprocess.call([sys.executable, "-c", code, *argv], env=env)

    from ..agent import evals

    evals.prepare_eval_db()
    out = evals.run(live=args.live, only=[x for x in args.only.split(",") if x])
    print(evals.text(out))
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0 if out.get("passed") == out.get("total") else 1
