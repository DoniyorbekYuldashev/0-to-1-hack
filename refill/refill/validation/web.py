"""Dashboard routes of the proof layer: /proof page, its JSON and the validation chart."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse, Response

router = APIRouter()
PAGE = Path(__file__).resolve().parent.parent / "web" / "static" / "proof.html"


def _json(obj) -> JSONResponse:
    return JSONResponse(content=json.loads(json.dumps(obj, ensure_ascii=False, default=str)))


@router.get("/proof")
async def proof_page():
    return FileResponse(PAGE)


@router.get("/api/proof/card")
async def proof_card(guests: int | None = None, control_share: float | None = None, base_rate: float | None = None):
    from .proof import venue_card

    return _json(await asyncio.to_thread(venue_card, guests, control_share, base_rate))


@router.get("/api/proof/validation")
async def proof_validation():
    from . import report

    return _json({"public": report.load("public"), "sim": report.load("sim"), "order_log": report.load("order_log")})


@router.get("/proof/chart.svg")
async def proof_chart():
    from . import report

    pub = report.load("public")
    if pub and pub.get("datasets"):
        return Response(report.chart_svg(pub), media_type="image/svg+xml")
    if report.CHART.exists():
        return FileResponse(report.CHART, media_type="image/svg+xml")
    return Response("<svg xmlns='http://www.w3.org/2000/svg'/>", media_type="image/svg+xml")
