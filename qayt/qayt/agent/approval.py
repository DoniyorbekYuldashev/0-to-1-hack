"""Approval gate: every action that touches guests, money or Delever data waits for the owner.

The agent (or any tool caller) can only *request*; the owner approves in Telegram / console / dashboard.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime

from .. import db
from ..config import TZ
from .log import log_event

KINDS = {"launch_campaign", "launch_quiet_hours", "capacity_override", "delever_write"}


def request(kind: str, summary: str, payload: dict) -> dict:
    if kind not in KINDS:
        raise ValueError(f"unknown approval kind {kind}")
    aid = "a_" + uuid.uuid4().hex[:10]
    db.execute("INSERT INTO approvals (approval_id, created_at, kind, summary, payload, status) VALUES (?, ?, ?, ?, ?, 'pending')",
               [aid, datetime.now(TZ).replace(tzinfo=None), kind, summary, json.dumps(payload, ensure_ascii=False, default=str)])
    log_event("approval_requested", {"approval_id": aid, "kind": kind, "summary": summary})
    return {"approval_id": aid, "status": "pending", "kind": kind, "summary": summary,
            "next": "the owner must approve (Telegram button, console, or dashboard)"}


def get(approval_id: str) -> dict | None:
    r = db.df("SELECT * FROM approvals WHERE approval_id = ?", [approval_id])
    if r.empty:
        return None
    d = r.iloc[0].to_dict()
    d["payload"] = json.loads(d["payload"])
    return d


def pending() -> list[dict]:
    r = db.df("SELECT approval_id, created_at, kind, summary, status FROM approvals WHERE status = 'pending' ORDER BY created_at")
    return r.to_dict("records")


def decide(approval_id: str, approve: bool, by: str = "owner") -> dict:
    a = get(approval_id)
    if a is None:
        return {"error": "unknown approval"}
    if a["status"] != "pending":
        return {"error": f"already {a['status']}", "approval_id": approval_id}
    now = datetime.now(TZ).replace(tzinfo=None)
    if not approve:
        db.execute("UPDATE approvals SET status='rejected', decided_at=?, decided_by=? WHERE approval_id=?", [now, by, approval_id])
        log_event("approval_rejected", {"approval_id": approval_id, "by": by})
        return {"approval_id": approval_id, "status": "rejected"}
    db.execute("UPDATE approvals SET status='approved', decided_at=?, decided_by=? WHERE approval_id=?", [now, by, approval_id])
    try:
        out = _execute(a["kind"], a["payload"], by)
        db.execute("UPDATE approvals SET status='executed' WHERE approval_id=?", [approval_id])
        log_event("approval_executed", {"approval_id": approval_id, "by": by, "result": out})
        return {"approval_id": approval_id, "status": "executed", "result": out}
    except Exception as e:
        db.execute("UPDATE approvals SET status='failed' WHERE approval_id=?", [approval_id])
        log_event("approval_failed", {"approval_id": approval_id, "error": repr(e)})
        return {"approval_id": approval_id, "status": "failed", "error": repr(e)}


def _execute(kind: str, payload: dict, by: str) -> dict:
    if kind == "launch_campaign":
        from ..outreach.dispatcher import launch

        return launch(payload["plan_id"], approved_by=by)
    if kind == "launch_quiet_hours":
        from ..quiet.run import launch as launch_quiet

        s = launch_quiet(payload["plan_id"], log=lambda *_: None)
        loc = (s.get("results") or {}).get("local") or {}
        return {"run_id": s.get("run_id"), "sent": s.get("sent"), "dry_run": s.get("dry_run"),
                "incremental_orders": (loc.get("incremental_orders") or {}).get("value"),
                "incremental_margin_uzs": (loc.get("incremental_margin_uzs") or {}).get("value")}
    if kind == "capacity_override":
        from ..analytics.capacity import set_capacity_override

        set_capacity_override(payload["branch_id"], payload.get("capacity"))
        return {"branch_id": payload["branch_id"], "capacity": payload.get("capacity")}
    if kind == "delever_write":
        from ..adapters.delever_mcp import call_tool_sync, classify

        if classify(payload["tool"]) != "write":
            raise PermissionError(f"tool {payload['tool']} is not an allowed write tool")
        return {"result": call_tool_sync(payload["tool"], payload.get("arguments", {}), allow_write=True)}
    raise ValueError(kind)
