"""Command line: `uv run qayt <command>`."""
from __future__ import annotations

import argparse
import json
import sys


def _utf8() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8()
    ap = argparse.ArgumentParser(prog="qayt", description="Qayt: AI growth agent for restaurants")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("simulate", help="generate 12 months of simulator data into var/qayt.duckdb")
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--guests", type=int, default=18000)

    b = sub.add_parser("brief", help="print the morning brief (console, with approval prompt)")
    b.add_argument("--budget", type=int, default=1_000_000)
    b.add_argument("--goal", default="sleeping")
    b.add_argument("--no-llm", action="store_true", help="skip the LLM debate, numbers only")
    b.add_argument("--yes", action="store_true", help="approve without asking (dry-run still applies)")
    b.add_argument("--no-prompt", action="store_true", help="print only, do not ask for approval")

    f = sub.add_parser("forecast", help="print the hourly forecast and quiet slots")
    f.add_argument("--days", type=int, default=2)

    p = sub.add_parser("plan", help="plan a campaign: bring back N guests or spend a budget")
    p.add_argument("--n", type=int, default=None, help="bring back N extra guests")
    p.add_argument("--budget", type=int, default=None)
    p.add_argument("--goal", default="sleeping")

    sub.add_parser("delever-discover", help="connect to Delever MCP, save tool schemas to qayt/data/delever_tools.json")
    sub.add_parser("delever-sync", help="pull data from Delever MCP into the local DB")

    a = sub.add_parser("ask", help="ask the agent a question (needs Claude credentials)")
    a.add_argument("question", nargs="+")

    sub.add_parser("bot", help="run the Telegram bot (console fallback without a token)")
    w = sub.add_parser("web", help="run the dashboard + REST API + MCP at /mcp")
    w.add_argument("--port", type=int, default=8700)
    sv = sub.add_parser("serve", help="one process: dashboard + REST + MCP (/mcp) + Telegram bot (if token set)")
    sv.add_argument("--port", type=int, default=8700)
    m = sub.add_parser("mcp", help="run the Qayt MCP server")
    m.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    m.add_argument("--port", type=int, default=8710)
    sub.add_parser("eval", help="model quality report on simulator truth")
    sub.add_parser("train", help="(re)train forecast + uplift models on the current data source")
    ap_ = sub.add_parser("approve", help="approve or reject a pending action")
    ap_.add_argument("approval_id")
    ap_.add_argument("--reject", action="store_true")

    wb = sub.add_parser("winback", help="run the win-back funnel end to end (dry-run) and print the manager report")
    wb.add_argument("--budget", type=int, default=1_000_000, help="total budget in so'm (SMS + discounts + calls)")
    wb.add_argument("--reserve", type=float, default=0.15, help="share of the budget reserved for wave-2 calls")
    wb.add_argument("--control", type=float, default=0.20, help="control group share in wave 1")
    wb.add_argument("--holdout", type=float, default=0.10, help="share of call-eligible non-responders not called")
    wb.add_argument("--window", type=int, default=7, help="return window in days (simulated)")
    wb.add_argument("--seed", type=int, default=7)
    wb.add_argument("--truth", choices=["segment", "neutral"], default="segment",
                    help="simulator's hidden reason mix (assumption): segment-dependent or the same for both")
    wb.add_argument("--no-services", action="store_true", help="do not start/use the SMS and call services "
                                                               "(in-process dry-run fallbacks)")
    wb.add_argument("--keep-services", action="store_true", help="leave services this command started running")
    wb.add_argument("--json", action="store_true", help="print the run summary as JSON too")
    wb.add_argument("--report", action="store_true", help="only print the report of the latest run (no new run)")
    wb.add_argument("--fix", metavar="REASON", help="closed loop: mark a problem fixed (preview the A/B/C SMS test)")
    wb.add_argument("--note", default="", help="with --fix: one line on what was fixed (goes into the SMS)")
    wb.add_argument("--discount", type=int, default=15, help="with --fix: offer discount, percent")
    wb.add_argument("--send-fix", action="store_true", help="with --fix: send it (dry-run unless QAYT_DRY_RUN=0)")
    wb.add_argument("--themes", action="store_true", help="weekly: group 'other' notes into themes with Claude "
                                                           "(skipped without credentials)")
    wb.add_argument("--spike", metavar="REASON", help="demo: add 5 simulated recent insights of REASON to the "
                                                      "latest run, so the emerging-problem alert shows")
    up = sub.add_parser("up", help="start SMS (8701) + call (8702, voice demo) services and the dashboard (8700)")
    up.add_argument("--port", type=int, default=8700)
    up.add_argument("--ignore-hours", action="store_true", help="voice demo may run outside 09:00-18:00 (rehearsal)")
    up.add_argument("--no-bot", action="store_true", help="do not start the Telegram bot")

    from .validation.cli import add_commands  # validate, import-data, agent-eval (proof layer)

    proof_cmds = add_commands(sub)
    args = ap.parse_args(argv)
    if args.cmd in proof_cmds:
        return proof_cmds[args.cmd](args)

    if args.cmd == "winback":
        return _winback(args)
    if args.cmd == "up":
        return _up(args)

    if args.cmd == "simulate":
        from .config import source
        from .data.simulator import run

        if source() != "simulator":
            print("QAYT_SOURCE is not 'simulator': refusing to overwrite real data. Unset it first.")
            return 2

        counts = run(seed=args.seed, n_guests=args.guests)
        print(json.dumps(counts, indent=1))
        from .analytics import models

        models.train_all(force=True)
        return 0
    if args.cmd == "brief":
        from .bot.console import run_console_brief

        return run_console_brief(budget=args.budget, goal=args.goal, use_llm=not args.no_llm,
                                 auto_yes=args.yes, prompt=not args.no_prompt)
    if args.cmd == "forecast":
        from .tools import core

        print(json.dumps(core.forecast_quiet_slots(days=args.days), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "plan":
        from .tools import core

        res = core.plan_campaign(goal=args.goal, bring_back_n=args.n, budget_uzs=args.budget)
        res.pop("_assignments", None)
        print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
        return 0
    if args.cmd == "delever-discover":
        from .adapters.delever_mcp import discover_sync

        print(json.dumps(discover_sync(), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "delever-sync":
        from .adapters.delever_mcp import DeleverSource

        print(json.dumps(DeleverSource().load(), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "ask":
        from .agent.harness import ask_or_fallback

        print(ask_or_fallback(" ".join(args.question)))
        return 0
    if args.cmd == "bot":
        from .bot.main import run_bot

        return run_bot()
    if args.cmd in ("web", "serve"):
        import os

        import uvicorn

        if args.cmd == "serve":
            os.environ["QAYT_WEB_RUN_BOT"] = "1"

        uvicorn.run("qayt.web.app:app", host="127.0.0.1", port=args.port, log_level="info")
        return 0
    if args.cmd == "mcp":
        from .mcp_server import run_server

        run_server(args.transport, args.port)
        return 0
    if args.cmd == "train":
        from .analytics import models

        print(json.dumps(models.train_all(force=True), ensure_ascii=False, indent=1, default=str))
        return 0
    if args.cmd == "approve":
        from .agent import approval

        print(json.dumps(approval.decide(args.approval_id, not args.reject, by="owner:cli"), ensure_ascii=False,
                         indent=1, default=str))
        return 0
    if args.cmd == "eval":
        from .analytics import models

        print(json.dumps(models.evaluate(), ensure_ascii=False, indent=1))
        return 0
    return 1


def _winback_extra(args) -> int:
    """--spike (SQLite only), --fix (needs DuckDB: forwarded to the running server when it holds the file), --report."""
    import duckdb
    import httpx

    from . import db
    from .config import env
    from .winback import fixloop, problems, report

    if args.spike:
        ids = problems.seed_spike(args.spike)
        print(f"added {len(ids)} simulated '{args.spike}' insights (source sim_spike) to the latest run")
    if args.fix:
        dry = env("QAYT_DRY_RUN", "1") != "0"
        try:
            db.connect()
            out = fixloop.mark_fixed(args.fix, args.note, discount_pct=args.discount, send=args.send_fix,
                                     dry_run=dry)
        except duckdb.IOException:
            print("DuckDB is held by the running Qayt server: POST /api/winback/fix")
            r = httpx.post("http://127.0.0.1:8700/api/winback/fix", timeout=300,
                           json={"reason": args.fix, "note": args.note, "discount_pct": args.discount,
                                 "send": args.send_fix},
                           headers={"x-owner-token": env("QAYT_OWNER_TOKEN", "") or ""})
            r.raise_for_status()
            out = r.json()
        print(fixloop.text(out))
    if args.themes:
        from .winback import store

        run = store.latest_run()
        th = problems.themes(store.insights(run["run_id"] if run else None))
        if th["skipped"]:
            print(f"themes skipped: {th['note']}")
        for t in th["themes"]:
            print(f"  {t['theme_uz']}: {t['count']} ({', '.join(t['refs'][:5])})")
    if args.report or args.spike:
        print()
        print(report.text(report.build()))
    return 0


def _winback(args) -> int:
    import duckdb
    import httpx

    from . import db
    from .winback import report, services
    from .winback.funnel import FunnelParams, run

    if args.spike or args.fix or args.report or args.themes:
        return _winback_extra(args)
    params = FunnelParams(budget_uzs=args.budget, call_reserve_share=args.reserve, control_share=args.control,
                          holdout_share=args.holdout, window_days=args.window, seed=args.seed, truth_mix=args.truth,
                          use_services=not args.no_services)
    try:
        db.connect()
    except duckdb.IOException:
        # `qayt serve` / `qayt up` owns the DuckDB file: run the funnel inside that process instead.
        print("DuckDB is held by the running Qayt server: running the funnel there (POST /api/winback/run)")
        r = httpx.post("http://127.0.0.1:8700/api/winback/run", json=params.__dict__, timeout=600)
        r.raise_for_status()
        out = r.json()
        print(out["text"])
        return 0
    procs = {}
    if not args.no_services:
        print("Services (contract v1.2, dry-run):")
        try:
            procs = services.start()
        except Exception as e:  # noqa: BLE001
            print(f"  could not start services ({e}); using in-process dry-run fallbacks")
    try:
        summary = run(params)
    finally:
        if procs and not args.keep_services:
            services.stop(procs)
    if "error" in summary:
        print(summary["error"])
        return 1
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1, default=str))
    print()
    msg = report.text(report.build(summary["run_id"]))
    where = report.send_telegram(msg)
    if where == "telegram":
        print(msg)
        print("\n(report also sent to the owner's Telegram chat)")
    return 0


def _up(args) -> int:
    import os

    import uvicorn

    from .winback import services

    print("Starting Qayt services (dry-run):")
    procs = services.start(call_mode="serve", ignore_hours=args.ignore_hours, quiet=True)
    if not args.no_bot:
        os.environ["QAYT_WEB_RUN_BOT"] = "1"
    print(f"\n  dashboard:      http://127.0.0.1:{args.port}/")
    print(f"  why guests left: http://127.0.0.1:{args.port}/winback")
    print("  voice demo:     http://localhost:8702/demo  (pick 'Interview')")
    print("  SMS service:    http://127.0.0.1:8701/docs\n  Ctrl+C stops everything.\n")
    try:
        uvicorn.run("qayt.web.app:app", host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        services.stop(procs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
