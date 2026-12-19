"""Launch an approved plan: store the campaign + assignments, send each contact through its channel."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta

import pandas as pd

from .. import db
from ..config import CAMPAIGN_WINDOW_DAYS, TZ, Guardrails
from ..analytics import planner
from .channels import get_channels


def build_request(row: dict, restaurant_id: str, campaign_id: str, send_at: str, dry_run: bool,
                  restaurant_name: str | None = None) -> dict:
    """One contract request (docs/outreach-contract.md v1.2). No phone numbers here."""
    offer = None
    if row.get("discount_pct") and row.get("promo_code"):
        offer = {"promo_code": row["promo_code"], "discount_pct": int(row["discount_pct"]), "dish": row.get("dish"),
                 "valid_from": row.get("valid_from"), "valid_to": row.get("valid_to")}
    return {
        "request_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"refill:{campaign_id}:{row['guest_ref']}")),
        "restaurant_id": restaurant_id, "restaurant_name": restaurant_name, "purpose": "offer",
        "campaign_id": campaign_id, "variant": row["variant"],
        "guest_ref": row["guest_ref"], "channel": row["channel"], "language": row.get("language") or "uz_latn",
        "message": row.get("message") or "", "offer": offer, "send_at": send_at,
        "consent": {"sms": bool(row.get("consent_sms")), "call": bool(row.get("consent_call"))},
        "dry_run": dry_run,
    }


def launch(plan_id: str, approved_by: str = "owner", dry_run: bool | None = None, limit: int | None = None) -> dict:
    g = Guardrails()
    dry = g.dry_run if dry_run is None else dry_run
    p = planner.load_plan(plan_id)
    a: pd.DataFrame = p["_assignments"]
    if limit:
        a = a.head(limit)
    rdf = db.df("SELECT restaurant_id, name FROM restaurants LIMIT 1")
    rest = rdf.restaurant_id[0]
    rest_name = str(rdf.name[0]).replace(" (demo)", "")
    campaign_id = "c_" + plan_id.removeprefix("p_")
    if db.scalar("SELECT count(*) FROM campaigns WHERE campaign_id = ?", [campaign_id]):
        return {"error": "already launched", "campaign_id": campaign_id}
    now = datetime.now(TZ).replace(tzinfo=None)
    start = pd.Timestamp(p["send_at"]).to_pydatetime()
    # in simulator mode the plan's day is "today"; keep its times as is
    summary = {k: v for k, v in p.items() if k not in ("_assignments", "curve")}
    db.execute(
        """INSERT INTO campaigns (campaign_id, restaurant_id, name, source, goal, created_at, start_at, end_at,
                                  budget_uzs, has_control, status, plan_json)
           VALUES (?, ?, ?, 'refill', ?, ?, ?, ?, ?, ?, 'running', ?)""",
        [campaign_id, rest, f"Refill: {p['goal']} ({p['as_of']})", p["goal"], now, start,
         start + timedelta(days=CAMPAIGN_WINDOW_DAYS), p.get("budget_uzs"), p.get("control", 0) > 0,
         json.dumps(summary, ensure_ascii=False, default=str)],
    )
    asg = pd.DataFrame({"campaign_id": campaign_id, "guest_ref": a.guest_ref, "variant": a.variant, "channel": a.channel,
                        "discount_pct": a.discount_pct.astype(int), "promo_code": a.promo_code, "assigned_at": now})
    con = db.connect()
    with db._lock:
        cur = con.cursor()
        cur.register("_asg", asg)
        cur.execute("INSERT INTO campaign_assignments SELECT * FROM _asg")
        cur.close()
    chans = get_channels(dry_run=dry)
    counts: dict[str, int] = {}
    events = []
    cost = 0
    for row in a.to_dict("records"):
        if row["variant"] == "control":
            counts["control_held_out"] = counts.get("control_held_out", 0) + 1
            continue
        req = build_request(row, rest, campaign_id, p["send_at"], dry, restaurant_name=rest_name)
        ch = chans[row["channel"]]
        res = ch.send(req)
        counts[res["status"]] = counts.get(res["status"], 0) + 1
        cost += int(res.get("cost_uzs") or 0)
        events.append({"event_id": "ev_" + uuid.uuid4().hex[:12], "request_id": req["request_id"],
                       "campaign_id": campaign_id, "guest_ref": row["guest_ref"], "channel": row["channel"],
                       "variant": row["variant"], "status": res["status"], "reason": res.get("reason"),
                       "cost_uzs": int(res.get("cost_uzs") or 0), "outcome": res.get("outcome"),
                       "event_at": now, "dry_run": bool(res.get("dry_run", dry))})
    if events:
        ev = pd.DataFrame(events)
        with db._lock:
            cur = con.cursor()
            cur.register("_ev", ev)
            cur.execute("INSERT INTO outreach_events SELECT * FROM _ev")
            cur.close()
        # the shared weekly frequency cap counts these messages too (quiet hours / win-back read the same store)
        from ..campaigns import store as cstore

        sent_at = pd.Timestamp(p["send_at"]).isoformat()
        cstore.record_contacts(campaign_id, "planner",
                               [(e["guest_ref"], e["channel"], sent_at) for e in events
                                if e["status"] in ("sent", "delivered", "queued")])
    return {"campaign_id": campaign_id, "dry_run": dry, "results": counts, "cost_uzs": cost,
            "approved_by": approved_by, "contacted": int((a.variant != "control").sum()),
            "control": int((a.variant == "control").sum())}
