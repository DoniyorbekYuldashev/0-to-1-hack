"""Dashboard + REST API (FastAPI). Also mounts the Refill MCP server (streamable HTTP) at /mcp.

Run: uv run refill web   ->  http://127.0.0.1:8700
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
    from ..config import source

    if source() == "delever":   # the first scenario detection takes ~20 s: do it now, not on the first page view
        def _warm():
            try:
                from ..delever import patterns as P
                from ..delever import scenarios as S

                if P.status().get("network"):
                    sm = S.summary_cached()
                    S.plan(save=False, sender=sm.get("restaurant"))   # warms detection and offers: the first
                                                                      # "Plan campaign" click is then quick
            except Exception:
                pass

        asyncio.get_running_loop().run_in_executor(None, _warm)
    srv = _get_mcp()
    bot_task = None
    if env("REFILL_WEB_RUN_BOT", "0") == "1" and env("TELEGRAM_BOT_TOKEN"):
        from ..bot.main import start_polling

        bot_task = asyncio.create_task(start_polling())
    async with srv.session_manager.run():
        yield
    if bot_task:
        bot_task.cancel()


app = FastAPI(title="Refill", version="0.1.0", lifespan=lifespan)


def _owner(token: str | None) -> None:
    """Approvals need the owner token when REFILL_OWNER_TOKEN is set (always set it when not on localhost)."""
    expected = env("REFILL_OWNER_TOKEN")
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
    return await _run(core.refill_earned)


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
async def resolve_contact_api(request: Request, body: dict = Body(...), x_refill_token: str | None = Header(default=None)):
    """For the sms/call services: phone for one guest at send time. Localhost only; never logged.

    If REFILL_INTERNAL_TOKEN is set, the caller must send it (X-Refill-Token header or ?token=). 404 = unknown guest.
    """
    if request.client and request.client.host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "local only")
    expected = env("REFILL_INTERNAL_TOKEN")
    given = x_refill_token or request.query_params.get("token")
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


# ---------------------------------------------------------------- win-back (SMS vs control groups)

@app.get("/winback")
async def winback_page():
    return FileResponse(STATIC / "winback.html")


def _json(x) -> JSONResponse:
    return JSONResponse(content=json.loads(json.dumps(x, ensure_ascii=False, default=str)))


@app.get("/api/winback/report")
async def winback_report_api():
    from ..winback import report

    def work():
        rep = report.build()
        return {**rep, "text": report.text(rep)}

    return _json(await _run(work))


@app.post("/api/winback/run")
async def winback_run_api(params: dict = Body(default_factory=dict), x_owner_token: str | None = Header(default=None)):
    """Run the funnel inside this process (it owns the DuckDB file). Dry-run unless REFILL_DRY_RUN=0."""
    _owner(x_owner_token)
    from ..winback import report
    from ..winback.funnel import FunnelParams, run

    p = FunnelParams.from_dict(params)
    p.dry_run = p.dry_run or env("REFILL_DRY_RUN", "1") != "0"

    def work():
        summary = run(p, log=lambda *_: None)
        rep = report.build(summary.get("run_id"))
        return {"summary": summary, "text": report.text(rep)}

    return _json(await _run(work))


# ---------------------------------------------------------------- quiet hours ("fill the quiet hours")

@app.get("/quiet")
async def quiet_page():
    return FileResponse(STATIC / "quiet.html")


@app.get("/api/quiet")
async def quiet_api():
    """The latest quiet-hours plan (public part) and the latest results, for the dashboard."""
    from ..campaigns import measure
    from ..campaigns import store as cstore
    from ..quiet import report as qreport
    from ..quiet.plan import KIND, latest_public

    def work():
        p = latest_public()
        run = cstore.latest(KIND)
        s = (run or {}).get("summary")
        return {"plan": p, "plan_text": qreport.plan_text(p) if p else None,
                "results": measure.public(s) if s else None, "results_text": qreport.results_text(s) if s else None}

    return _json(await _run(work))


@app.post("/api/quiet/run")
async def quiet_run_api(body: dict = Body(default_factory=dict), x_owner_token: str | None = Header(default=None)):
    """Plan (and unless plan_only, send in dry-run and measure) quiet-hours offers inside this process."""
    _owner(x_owner_token)
    from ..campaigns import measure
    from ..quiet import report as qreport
    from ..quiet.plan import QuietParams, plan, public
    from ..quiet.run import launch

    known = set(QuietParams.__dataclass_fields__)
    prm = {k: v for k, v in (body.get("params") or {}).items() if k in known}
    if prm.get("branches"):
        prm["branches"] = tuple(prm["branches"])
    qp = QuietParams(**prm)

    def work():
        p = plan(qp)
        if "error" in p:
            return {"error": p["error"], "text": p["error"]}
        text = qreport.plan_text(p)
        out = {"plan": public(p)}
        if not body.get("plan_only"):
            s = launch(p, dry_run=True if env("REFILL_DRY_RUN", "1") != "0" else None, log=lambda *_: None)
            out["results"] = measure.public(s)
            text += "\n\n" + qreport.results_text(s)
        return out | {"text": text}

    return _json(await _run(work))


# ---------------------------------------------------------------- real Delever data (local only, read-only)

def _nan_free(x):
    if isinstance(x, float) and x != x:
        return None
    if isinstance(x, dict):
        return {k: _nan_free(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_nan_free(v) for v in x]
    return x


@app.get("/delever")
async def delever_page():
    return FileResponse(STATIC / "delever.html")


@app.get("/api/delever/overview")
async def delever_overview():
    from ..delever import patterns as P
    from ..tools.delever_tools import delever_schema

    def work():
        st = P.status()
        if not st.get("synced"):
            return {"status": st}
        d = P.load()
        hourly = P.hourly_load(d)[["branch", "hour", "pct_of_peak", "per_hour"]].to_dict("records")
        return {"status": st, "patterns": P.patterns(d), "segments": P.segments(d), "hourly": hourly,
                "quiet": P.quiet_windows(d)[:10], "schema": delever_schema()}

    return _json(_nan_free(json.loads(json.dumps(await _run(work), default=str))))


@app.get("/api/delever/plan")
async def delever_plan(budget: int = 2_000_000, goal: str = "best", commission: float | None = None,
                       max_discount: float = 0.20):
    from ..delever import offers

    def work():
        try:
            return offers.plan(budget=budget, goal=goal, commission=commission, max_level=max_discount)
        except (FileNotFoundError, ValueError) as e:
            return {"error": str(e)}

    return _json(_nan_free(json.loads(json.dumps(await _run(work), default=str))))


@app.get("/api/delever/send_list/{plan_id}.csv")
async def delever_send_list(plan_id: str):
    from fastapi.responses import Response

    from ..delever import outreach

    try:
        body = await _run(lambda: outreach.send_list_csv(plan_id))
    except (FileNotFoundError, ValueError) as e:
        return JSONResponse(status_code=404, content={"error": str(e)})
    return Response("\ufeff" + body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="refill_{plan_id}.csv"'})


@app.get("/api/delever/measure/{plan_id}")
async def delever_measure(plan_id: str):
    from ..delever import outreach

    def work():
        try:
            return outreach.measure(plan_id)
        except (FileNotFoundError, ValueError) as e:
            return {"error": str(e)}

    return _json(_nan_free(json.loads(json.dumps(await _run(work), default=str))))


@app.get("/api/delever/scenarios")
async def delever_scenarios():
    from ..delever import patterns as P
    from ..delever import scenarios as S

    def work():
        if not P.status().get("synced"):
            return {"network": False}
        return S.summary_cached()

    return _json(_nan_free(json.loads(json.dumps(await _run(work), default=str))))


@app.get("/api/delever/plans")
async def delever_plans():
    from ..delever import outreach

    return _json(await _run(outreach.plans))


# the manager's app: /app/ (static single-page app) + its JSON API under /api/app (docs/web-app-api.md)
from .app_api import router as _app_router  # noqa: E402

app.include_router(_app_router)
APP_DIR = STATIC / "app"


@app.get("/app")
async def app_root_redirect():
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/app/")


@app.get("/app/")
async def app_index():
    f = APP_DIR / "index.html"
    if not f.exists():
        return JSONResponse(status_code=404, content={"error": "the app is not built yet"})
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


@app.get("/app/{path:path}")
async def app_file(path: str):
    f = (APP_DIR / path).resolve()
    if not str(f).startswith(str(APP_DIR.resolve())) or not f.is_file():
        return JSONResponse(status_code=404, content={"error": "not found"})
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


# public landing page. The router (deploy/Caddyfile.local) serves it at the site root; "/" here stays the dashboard.
LANDING_DIR = STATIC / "landing"


@app.get("/landing")
async def landing_redirect():
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/landing/")


@app.get("/landing/")
async def landing_index():
    return FileResponse(LANDING_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/landing/{path:path}")
async def landing_file(path: str):
    f = (LANDING_DIR / path).resolve()
    if not str(f).startswith(str(LANDING_DIR.resolve())) or not f.is_file():
        return JSONResponse(status_code=404, content={"error": "not found"})
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


# proof layer: /proof page ("Can we prove it at your size?" card, out-of-sample validation chart)
from ..validation.web import router as _proof_router  # noqa: E402

app.include_router(_proof_router)

# MCP over streamable HTTP at /mcp (mounted last so it does not shadow the routes above)
_mcp_app = _get_mcp().streamable_http_app(streamable_http_path="/mcp")
app.mount("/", _mcp_app)
