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

    args = ap.parse_args(argv)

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


if __name__ == "__main__":
    raise SystemExit(main())
