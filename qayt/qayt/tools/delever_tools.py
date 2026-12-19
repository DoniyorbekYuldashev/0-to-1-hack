"""Agent tools on the restaurant's real Delever data (synced read-only into var/qayt_delever.duckdb)."""
from __future__ import annotations

import json

from ..config import DATA_DIR
from .registry import tool


def _need_sync():
    from ..delever import patterns as P

    st = P.status()
    if not st.get("synced"):
        raise RuntimeError("no Delever data synced yet: the owner runs `uv run qayt delever-login`, then "
                           "`uv run qayt delever-sync`")
    return P


@tool("delever_status", "Is real Delever data synced: restaurant, period, orders, branches, read calls used.")
def delever_status():
    from ..delever import patterns as P

    return P.status()


@tool("delever_schema",
      "What Refill learned about the Delever database: tools read, fields and types, which fields hold personal data "
      "(dropped at sync), status ids, paging and date conventions.")
def delever_schema():
    s = json.loads((DATA_DIR / "delever_schema.json").read_text(encoding="utf-8"))
    return {"conventions": s["_conventions"], "statuses": s["statuses"],
            "tools": {k: {"grain": v.get("grain"), "fields": list(v.get("fields", {})), "pii_dropped": v.get("pii", [])}
                      for k, v in s["tools"].items()},
            "read_only": "only allowlisted get_/search_ tools are callable; writes and deletes are refused in code"}


@tool("delever_patterns",
      "Headline patterns in the real orders: channel mix (aggregator vs own), quiet hours per branch, drifting "
      "regulars, who needs a discount and who does not, promo-day spikes, dishes sold together, stop-list conflicts.")
def delever_patterns():
    return _need_sync().patterns()


@tool("delever_segments", "Real guests by segment (regular, drifting, lapsed, new, one_time) and flags "
                          "(discount hunters, full-price regulars, mixed channel, reachable in own channels).")
def delever_segments():
    P = _need_sync()
    return P.segments(P.load())


@tool("delever_quiet_windows", "Daytime hours where each branch runs below 45% of its own peak (real orders).",
      {"limit": {"type": "integer", "description": "max windows, default 10"}})
def delever_quiet_windows(limit: int = 10):
    P = _need_sync()
    return P.quiet_windows(P.load())[:limit]


@tool("delever_plan_offers",
      "Personal offers within a budget on real guests: per guest the best offer (reminder or 10/15/20% on their "
      "usual dish, or aimed at a habit they dropped: weekday lunch, a usual dish, the own channel), the chance they order "
      "anyway, the extra chance the offer adds, expected payback; for the plan: payoff range, chance it pays off, "
      "break-even, control groups, and the 'send 15% to everyone' comparison. Nothing is sent.",
      {"budget": {"type": "integer", "description": "so'm, default 2 000 000"},
       "goal": {"type": "string", "enum": ["best", "routine", "winback", "frequency", "quiet_hours", "direct"]},
       "commission": {"type": "number", "description": "aggregator commission share, e.g. 0.2 (assumption)"},
       "max_discount": {"type": "number", "description": "highest discount level allowed, e.g. 0.15"}})
def delever_plan_offers(budget: int = 2_000_000, goal: str = "best", commission: float | None = None,
                        max_discount: float = 0.20):
    from ..delever import offers

    _need_sync()
    p = offers.plan(budget=budget, goal=goal, commission=commission, max_level=max_discount)
    p["top_offers"] = p.get("top_offers", [])[:8]
    return p


@tool("delever_explain_guest", "Why Refill would (or would not) give one real guest an offer: rhythm, channel mix, "
                               "discount use, chance to order anyway, chosen offer.",
      {"guest_ref": {"type": "string"}}, ["guest_ref"])
def delever_explain_guest(guest_ref: str):
    from ..delever import offers

    _need_sync()
    return offers.explain_guest(guest_ref)


@tool("delever_routines",
      "Habits of real guests and the ones that went quiet: guests who still order but dropped one habit (weekday lunch, "
      "a dish they always added, ordering in the own bot/app), how many, usual rhythm vs now, what it is worth per month. "
      "With several restaurants in the data, each restaurant is a habit too (network mode).")
def delever_routines():
    from ..delever import routines as R

    return R.summary(_need_sync().load())


@tool("delever_guest_routines", "One real guest's habits with their rhythm and which ones went quiet.",
      {"guest_ref": {"type": "string"}}, ["guest_ref"])
def delever_guest_routines(guest_ref: str):
    from ..delever import routines as R

    return R.guest_routines(_need_sync().load(), guest_ref)


@tool("delever_send_list",
      "The send list of a saved offer plan: per guest the personal promo code, offer, send time (09:00-18:00 only), "
      "validity and the message in Uzbek and Russian. Dry-run: Refill never sends and never writes to Delever.",
      {"plan_id": {"type": "string"}, "limit": {"type": "integer"}}, ["plan_id"])
def delever_send_list(plan_id: str, limit: int = 10):
    from ..delever import outreach

    rows = outreach.send_list(plan_id)
    return {"plan_id": plan_id, "guests": len(rows), "rows": rows[:limit], "dry_run": True}


@tool("delever_measure",
      "Measured result of a saved offer plan after a new sync: share of treated vs local-control guests who ordered, "
      "lift with 95% interval, extra orders, money kept after food cost and discounts.",
      {"plan_id": {"type": "string"}}, ["plan_id"])
def delever_measure(plan_id: str):
    from ..delever import outreach

    _need_sync()
    return outreach.measure(plan_id)
