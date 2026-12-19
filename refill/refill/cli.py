"""Command line: `uv run refill <command>`."""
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
    ap = argparse.ArgumentParser(prog="refill", description="Refill: AI growth agent for restaurants")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("simulate", help="generate 12 months of simulator data into var/refill.duckdb")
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

    sub.add_parser("delever-discover", help="connect to Delever MCP, save tool schemas to refill/data/delever_tools.json")
    sub.add_parser("delever-login", help="sign in to Delever MCP in the browser (OAuth); tokens stay in var/")
    ds = sub.add_parser("delever-sync", help="pull real orders from Delever (read-only, no personal data) into var/")
    ds.add_argument("--days", type=int, default=35)
    ds.add_argument("--concurrency", type=int, default=4)
    ds.add_argument("--fixture", nargs="?", const="default", default=None, choices=["default", "network"],
                    help="use the built-in fake Delever (no sign-in); `--fixture network` = five simulated "
                         "restaurants with the seven planted scenarios")
    sub.add_parser("delever-patterns", help="print patterns found in the synced Delever data")
    do = sub.add_parser("delever-offers", help="plan personal offers within a budget on the synced Delever data")
    do.add_argument("--budget", type=int, default=2_000_000)
    do.add_argument("--goal", default="best", choices=["best", "routine", "winback", "frequency", "quiet_hours", "direct"])
    do.add_argument("--commission", type=float, default=None)
    do.add_argument("--export", default=None, help="also write the send list (codes, texts, times) to this CSV file")
    dm = sub.add_parser("delever-measure", help="treated vs control for a saved offer plan (after a new sync)")
    dm.add_argument("plan_id", nargs="?", default=None, help="default: the latest plan")

    a = sub.add_parser("ask", help="ask the agent a question (needs Claude credentials)")
    a.add_argument("question", nargs="+")

    sub.add_parser("bot", help="run the Telegram bot (console fallback without a token)")
    w = sub.add_parser("web", help="run the dashboard + REST API + MCP at /mcp")
    w.add_argument("--port", type=int, default=8700)
    w.add_argument("--host", default=None, help="bind address (default env REFILL_HOST or 127.0.0.1)")
    sv = sub.add_parser("serve", help="one process: dashboard + REST + MCP (/mcp) + Telegram bot (if token set)")
    sv.add_argument("--port", type=int, default=8700)
    sv.add_argument("--host", default=None, help="bind address (default env REFILL_HOST or 127.0.0.1)")
    m = sub.add_parser("mcp", help="run the Refill MCP server")
    m.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    m.add_argument("--port", type=int, default=8710)
    sub.add_parser("eval", help="model quality report on simulator truth")
    sub.add_parser("train", help="(re)train forecast + uplift models on the current data source")
    ap_ = sub.add_parser("approve", help="approve or reject a pending action")
    ap_.add_argument("approval_id")
    ap_.add_argument("--reject", action="store_true")

    wb = sub.add_parser("winback", help="win-back: lapsed guests -> SMS with a promo code vs control groups (dry-run)")
    wb.add_argument("--budget", type=int, default=1_000_000, help="budget in so'm (SMS + discounts)")
    wb.add_argument("--control", type=float, default=None,
                    help="local control share (default: Mindbox rule 50/50 small, 90/10 large, off once proven)")
    wb.add_argument("--window", type=int, default=7, help="return window in days (simulated)")
    wb.add_argument("--seed", type=int, default=7)
    wb.add_argument("--truth", choices=["segment", "neutral"], default="segment",
                    help="simulator's hidden reason mix (assumption): segment-dependent or the same for both")
    wb.add_argument("--no-services", action="store_true", help="do not start/use the SMS service (in-process dry-run "
                                                               "fallback)")
    wb.add_argument("--keep-services", action="store_true", help="leave the SMS service running if this command "
                                                                 "started it")
    wb.add_argument("--json", action="store_true", help="print the run summary as JSON too")
    wb.add_argument("--report", action="store_true", help="only print the report of the latest run (no new run)")
    qh = sub.add_parser("quiet", help="fill the quiet hours: forecast vs capacity per branch, offers to "
                                      "discount-sensitive guests vs control groups, results (dry-run)")
    qh.add_argument("--day", default="tomorrow", help="today | tomorrow | YYYY-MM-DD (default tomorrow)")
    qh.add_argument("--budget", type=int, default=1_000_000, help="budget in so'm (discounts, gifts, SMS)")
    qh.add_argument("--branch", action="append", help="limit to a branch_id (repeatable)")
    qh.add_argument("--control", type=float, default=None,
                    help="local control share (default: Mindbox rule 50/50 small, 90/10 large, off once proven)")
    qh.add_argument("--max-discount", type=int, default=None, help="cap the discount, percent")
    qh.add_argument("--seed", type=int, default=7)
    qh.add_argument("--plan-only", action="store_true", help="print the plan and the brief line; send nothing")
    qh.add_argument("--no-services", action="store_true", help="SMS through the in-process dry-run fallback")
    qh.add_argument("--json", action="store_true", help="print the plan and results as JSON too")
    up = sub.add_parser("up", help="start the SMS service (8701) and the dashboard (8700)")
    up.add_argument("--port", type=int, default=8700)
    up.add_argument("--no-bot", action="store_true", help="do not start the Telegram bot")

    from .validation.cli import add_commands  # validate, import-data, agent-eval (proof layer)

    proof_cmds = add_commands(sub)
    args = ap.parse_args(argv)
    if args.cmd in proof_cmds:
        return proof_cmds[args.cmd](args)

    if args.cmd == "winback":
        return _winback(args)
    if args.cmd == "quiet":
        return _quiet(args)
    if args.cmd == "up":
        return _up(args)

    if args.cmd == "simulate":
        from .config import source
        from .data.simulator import run

        if source() != "simulator":
            print("REFILL_SOURCE is not 'simulator': refusing to overwrite real data. Unset it first.")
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
    if args.cmd == "delever-login":
        import asyncio

        from .delever.client import whoami

        print(json.dumps(asyncio.run(whoami(interactive=True)), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "delever-sync":
        import asyncio

        from .delever.sync import sync

        fx = "network" if args.fixture == "network" else bool(args.fixture)
        out = asyncio.run(sync(days=args.days, fixture=fx, concurrency=args.concurrency, progress=print))
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
        return 0
    if args.cmd == "delever-patterns":
        from .delever.patterns import patterns

        r = patterns()
        print(f"{r['restaurant']}  {r['period']}  orders {r['orders']}  guests {r['guests']}")
        for p in r["patterns"]:
            print(f"- {p['title']}: {p['finding']}")
        return 0
    if args.cmd == "delever-offers":
        from .delever import outreach
        from .delever.offers import plan

        p = plan(args.budget, args.goal, args.commission)
        print(json.dumps(p, ensure_ascii=False, indent=1, default=str))
        if args.export and p.get("plan_id"):
            with open(args.export, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write(outreach.send_list_csv(p["plan_id"]))
            print(f"send list ({p['treated']} guests, dry-run, nothing sent) -> {args.export}")
        return 0
    if args.cmd == "delever-measure":
        from .delever import outreach

        pid = args.plan_id or next((x["plan_id"] for x in outreach.plans(1)), None)
        if not pid:
            print("no saved plans yet: run `refill delever-offers` first")
            return 1
        print(json.dumps(outreach.measure(pid), ensure_ascii=False, indent=1, default=str))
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
            os.environ["REFILL_WEB_RUN_BOT"] = "1"

        host = args.host or os.environ.get("REFILL_HOST") or "127.0.0.1"
        uvicorn.run("refill.web.app:app", host=host, port=args.port, log_level="info", proxy_headers=True,
                    forwarded_allow_ips=os.environ.get("REFILL_FORWARDED_ALLOW_IPS", "127.0.0.1"))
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


def _winback(args) -> int:
    import duckdb
    import httpx

    from . import db
    from .winback import report, services
    from .winback.funnel import FunnelParams, run

    if args.report:
        print(report.text(report.build()))
        return 0
    params = FunnelParams(budget_uzs=args.budget, control_share=args.control, window_days=args.window, seed=args.seed,
                          truth_mix=args.truth, use_services=not args.no_services)
    try:
        db.connect()
    except duckdb.IOException:
        # `refill serve` / `refill up` owns the DuckDB file: run the funnel inside that process instead.
        print("DuckDB is held by the running Refill server: running the funnel there (POST /api/winback/run)")
        r = httpx.post("http://127.0.0.1:8700/api/winback/run", json=params.__dict__, timeout=600,
                       headers=_owner_header())
        r.raise_for_status()
        print(r.json()["text"])
        return 0
    procs = {}
    if not args.no_services:
        print("SMS service (contract v1.2, dry-run):")
        try:
            procs = services.start()
        except Exception as e:  # noqa: BLE001
            print(f"  could not start the SMS service ({e}); using the in-process dry-run fallback")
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


def _owner_header() -> dict:
    from .config import env

    tok = env("REFILL_OWNER_TOKEN", "") or ""
    return {"x-owner-token": tok} if tok else {}


def _quiet(args) -> int:
    import duckdb
    import httpx

    from . import db
    from .quiet import report as qreport
    from .quiet.plan import QuietParams, plan, public
    from .quiet.run import launch
    from .winback import services

    params = QuietParams(day=args.day, budget_uzs=args.budget, branches=tuple(args.branch) if args.branch else None,
                         control_share=args.control, max_discount_pct=args.max_discount, seed=args.seed)
    try:
        db.connect()
    except duckdb.IOException:
        print("DuckDB is held by the running Refill server: running quiet hours there (POST /api/quiet/run)")
        body = {"params": {k: (list(v) if isinstance(v, tuple) else v) for k, v in params.__dict__.items()},
                "plan_only": args.plan_only}
        r = httpx.post("http://127.0.0.1:8700/api/quiet/run", json=body, timeout=600, headers=_owner_header())
        r.raise_for_status()
        print(r.json()["text"])
        return 0
    p = plan(params)
    if "error" in p:
        print(p["error"])
        return 1
    if args.plan_only:
        print(qreport.plan_text(p))
        if args.json:
            print(json.dumps(public(p), ensure_ascii=False, indent=1, default=str))
        return 0
    print("Reja tayyor, takliflar dry-run'da yuborilmoqda va simulyatsiya qilingan kun o'lchanmoqda...")
    procs = {}
    if not args.no_services:
        try:
            procs = services.start(log=lambda *_: None)
        except Exception as e:  # noqa: BLE001
            print(f"(SMS service not started: {e}; using the in-process dry-run fallback)")
    try:
        s = launch(p, use_services=not args.no_services, log=lambda *_: None)
    finally:
        if procs:
            services.stop(procs)
    print(qreport.results_text(s))
    if args.json:
        print(json.dumps(s, ensure_ascii=False, indent=1, default=str))
    return 0


def _up(args) -> int:
    import os

    import uvicorn

    from .winback import services

    print("Starting Refill (dry-run):")
    procs = services.start(quiet=True)
    if not args.no_bot:
        os.environ["REFILL_WEB_RUN_BOT"] = "1"
    print(f"\n  dashboard:    http://127.0.0.1:{args.port}/")
    print(f"  quiet hours:  http://127.0.0.1:{args.port}/quiet")
    print(f"  win-back:     http://127.0.0.1:{args.port}/winback")
    print("  SMS service:  http://127.0.0.1:8701/docs\n  Ctrl+C stops everything.\n")
    try:
        uvicorn.run("refill.web.app:app", host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        services.stop(procs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
