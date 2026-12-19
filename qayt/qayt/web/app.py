"""Dashboard + REST API (FastAPI). Also mounts the Qayt MCP server (streamable HTTP) at /mcp.

Run: uv run qayt web   ->  http://127.0.0.1:8700
"""
from __future__ import annotations

import asyncio
import hmac
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from ..agent import approval
from ..analytics import models
from ..config import env
from ..tools import core
from ..tools.registry import TOOLS, call, to_json

STATIC = Path(__file__).parent / "static"
_mcp = None


def _get_mcp():
    global _mcp
    if _mcp is None:
        from ..mcp_server import build

        _mcp = build()
    return _mcp


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(models.train_all)
    srv = _get_mcp()
    bot_task = None
    if env("QAYT_WEB_RUN_BOT", "0") == "1" and env("TELEGRAM_BOT_TOKEN"):
        from ..bot.main import start_polling

        bot_task = asyncio.create_task(start_polling())
    async with srv.session_manager.run():
        yield
    if bot_task:
        bot_task.cancel()


app = FastAPI(title="Qayt", version="0.1.0", lifespan=lifespan)


def _owner(token: str | None) -> None:
    """Approvals need the owner token when QAYT_OWNER_TOKEN is set (always set it when not on localhost)."""
    expected = env("QAYT_OWNER_TOKEN")
    if expected and not (token and hmac.compare_digest(token, expected)):
        raise HTTPException(401, "owner token required")


async def _run(fn, *a, **kw):
    return await asyncio.to_thread(fn, *a, **kw)


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/overview")
async def overview():
    return await _run(core.get_overview)


@app.get("/api/forecast")
async def forecast_api(days: int = 2, branch_id: str | None = None):
    return await _run(core.forecast_quiet_slots, days=days, branch_id=branch_id, include_hours=True)


@app.get("/api/peak_shaving")
async def peak_api(day: str | None = None):
    return await _run(core.peak_shaving_plan, day=day)


@app.get("/api/campaigns")
async def campaigns_api():
    def work():
        out = []
        for c in core.list_campaigns()["campaigns"]:
            try:
                m = core.campaign_results(c["campaign_id"])
            except Exception as e:  # noqa: BLE001
                m = {"error": repr(e)}
            out.append({**c, "results": m})
        return {"campaigns": out}

    return await _run(work)


@app.get("/api/earned")
async def earned_api():
    return await _run(core.qayt_earned)


@app.get("/api/plan")
async def plan_api(goal: str = "sleeping", budget_uzs: int | None = 1_000_000, bring_back_n: int | None = None):
    return await _run(core.plan_campaign, goal=goal, budget_uzs=None if bring_back_n else budget_uzs, bring_back_n=bring_back_n)


@app.get("/api/brief")
async def brief_api(budget_uzs: int = 1_000_000, goal: str = "sleeping"):
    """Preview only: no approval is created (the Telegram/console brief creates one)."""
    from ..bot.brief import build_brief

    def work():
        b = build_brief(budget_uzs=budget_uzs, goal=goal, use_llm=False, create_approval=False)
        return json.loads(to_json({k: v for k, v in b.items() if k != "plan"}))

    return await _run(work)


@app.get("/api/approvals")
async def approvals_api():
    return {"pending": await _run(approval.pending)}


@app.post("/api/approvals/{approval_id}/{decision}")
async def decide_api(approval_id: str, decision: str, x_owner_token: str | None = Header(default=None)):
    _owner(x_owner_token)
    if decision not in ("approve", "reject"):
        raise HTTPException(400, "approve or reject")
    return await _run(approval.decide, approval_id, decision == "approve", "owner:dashboard")


@app.get("/api/tools")
async def tools_api():
    return {"tools": [{"name": t.name, "description": t.description, "kind": t.kind, "input_schema": t.input_schema}
                      for t in TOOLS.values()]}


@app.post("/api/tools/{name}")
async def tool_call_api(name: str, args: dict = Body(default_factory=dict)):
    if name not in TOOLS:
        raise HTTPException(404, "unknown tool")
    try:
        return JSONResponse(content=json.loads(to_json(await _run(call, name, args))))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e)) from e


@app.post("/internal/resolve_contact")
async def resolve_contact_api(request: Request, body: dict = Body(...), x_qayt_token: str | None = Header(default=None)):
    """For the sms/call services: phone for one guest at send time. Localhost only; never logged.

    If QAYT_INTERNAL_TOKEN is set, the caller must send it (X-Qayt-Token header or ?token=). 404 = unknown guest.
    """
    if request.client and request.client.host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "local only")
    expected = env("QAYT_INTERNAL_TOKEN")
    given = x_qayt_token or request.query_params.get("token")
    if expected and not (given and hmac.compare_digest(given, expected)):
        raise HTTPException(401, "token required")
    if not body.get("restaurant_id") or not body.get("guest_ref"):
        raise HTTPException(422, "restaurant_id and guest_ref required")
    from ..config import Guardrails
    from ..outreach.resolver import default_resolver

    res = await _run(default_resolver(Guardrails().dry_run).resolve_contact, body["restaurant_id"], body["guest_ref"])
    if not res or not res.get("phone"):
        raise HTTPException(404, "unknown guest")
    return {"phone": res["phone"]}


# ---------------------------------------------------------------- win-back funnel ("why guests left")

@app.get("/winback")
async def winback_page():
    return FileResponse(STATIC / "winback.html")


@app.get("/api/winback/report")
async def winback_report_api():
    from ..winback import report

    def work():
        rep = report.build()
        return {**rep, "text": report.text(rep)}

    return JSONResponse(content=json.loads(json.dumps(await _run(work), ensure_ascii=False, default=str)))


@app.post("/api/winback/run")
async def winback_run_api(params: dict = Body(default_factory=dict), x_owner_token: str | None = Header(default=None)):
    """Run the funnel inside this process (it owns the DuckDB file). Dry-run unless QAYT_DRY_RUN=0."""
    _owner(x_owner_token)
    from ..winback import report
    from ..winback.funnel import FunnelParams, run

    known = set(FunnelParams.__dataclass_fields__)
    p = FunnelParams(**{k: v for k, v in params.items() if k in known})
    p.dry_run = p.dry_run or env("QAYT_DRY_RUN", "1") != "0"

    def work():
        summary = run(p, log=lambda *_: None)
        rep = report.build(summary.get("run_id"))
        return {"summary": summary, "text": report.text(rep)}

    return JSONResponse(content=json.loads(json.dumps(await _run(work), ensure_ascii=False, default=str)))


@app.post("/api/winback/fix")
async def winback_fix_api(body: dict = Body(...), x_owner_token: str | None = Header(default=None)):
    """Closed loop: the manager marks a problem fixed. send=false previews the arms and SMS texts; send=true sends
    "we fixed it" + offer (A) / offer only (B) / nothing (C) through the SMS service. Dry-run unless QAYT_DRY_RUN=0
    and the body says dry_run=false."""
    _owner(x_owner_token)
    from ..winback import fixloop

    dry = env("QAYT_DRY_RUN", "1") != "0" or body.get("dry_run", True) is not False

    def work():
        return fixloop.mark_fixed(str(body.get("reason") or ""), str(body.get("note") or ""),
                                  discount_pct=int(body.get("discount_pct") or 15), send=bool(body.get("send")),
                                  dry_run=dry)

    try:
        out = await _run(work)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return JSONResponse(content=json.loads(json.dumps(out, ensure_ascii=False, default=str)))


@app.post("/internal/outreach_result")
async def outreach_result_api(request: Request, body: dict = Body(...), x_qayt_token: str | None = Header(default=None)):
    """Contract v1.2: a channel posts a finished Result (e.g. an interview call with its insight). Localhost only.

    Stores the insight by guest_ref only (no transcript, no phone). Same token rule as the contact resolver.
    """
    if request.client and request.client.host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "local only")
    expected = env("QAYT_INTERNAL_TOKEN")
    given = x_qayt_token or request.query_params.get("token")
    if expected and not (given and hmac.compare_digest(given, expected)):
        raise HTTPException(401, "token required")
    from ..winback import store

    guest_ref = str(body.get("guest_ref") or "")
    insight = body.get("insight")
    if not guest_ref or not isinstance(insight, dict):
        return {"ok": True, "stored": False}
    run = store.latest_run()
    in_run = bool(run and body.get("campaign_id") and body.get("campaign_id") == run["campaign_id"])
    iid = await _run(store.add_insight, insight, guest_ref=guest_ref, origin="funnel" if in_run else "live",
                     run_id=run["run_id"] if in_run else None, request_id=body.get("request_id"),
                     campaign_id=body.get("campaign_id"))
    return {"ok": True, "stored": True, "insight_id": iid}


# proof layer: /proof page ("Can we prove it at your size?" card, out-of-sample validation chart)
from ..validation.web import router as _proof_router  # noqa: E402

app.include_router(_proof_router)

# MCP over streamable HTTP at /mcp (mounted last so it does not shadow the routes above)
_mcp_app = _get_mcp().streamable_http_app(streamable_http_path="/mcp")
app.mount("/", _mcp_app)
