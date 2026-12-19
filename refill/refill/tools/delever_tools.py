"""Agent tools on the restaurant's real Delever data (synced read-only into var/refill_delever.duckdb)."""
from __future__ import annotations

import json

from ..config import DATA_DIR
from .registry import tool


def _need_sync():
    from ..delever import patterns as P

    st = P.status()
    if not st.get("synced"):
        raise RuntimeError("no Delever data synced yet: the owner runs `uv run refill delever-login`, then "
                           "`uv run refill delever-sync`")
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
       "goal": {"type": "string", "enum": ["best", "routine", "winback", "frequency", "quiet_hours", "direct",
                                           "scenarios", "price_switch", "taste_match", "network_gap", "moved",
                                           "big_table", "dish_back", "away"],
                "description": "best/routine/...: one restaurant's data. scenarios or one scenario goal: the seven "
                               "network scenarios (simulated network), each with its own offer and control group"},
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


# ---------------------------------------------------------------- the seven network scenarios (simulated network)

def _need_network():
    from ..delever import scenarios as S

    P = _need_sync()
    d = P.load()
    if not S.has_network(d):
        raise RuntimeError("no network data: run `uv run refill delever-sync --fixture network` (simulated network: "
                           "invented restaurants, guests and numbers)")
    return S, d


def _trim_example(card: dict, dots: int = 40) -> dict:
    ex = card.get("example")
    if ex and ex.get("timeline"):
        ex = {**ex, "timeline": ex["timeline"][-dots:]}
    return {**card, "example": ex}


@tool("delever_scenarios",
      "The seven network scenarios on the simulated network: per scenario how many guests, how many reachable, money "
      "at stake per month, the reason and the personal offer of one example guest, and the measured result against "
      "control after the simulated week. Scenarios: 1 price switch, 2 taste match (for Chain E), 3 quiet here / active "
      "elsewhere, 12 moved not left, 16 the dish that vanished, 14 the big table, 21 away not gone.")
def delever_scenarios():
    S, d = _need_network()
    out = S.summary_cached()
    keep_ex = ("guest_ref", "money_30d", "gap_d", "rec_d", "check", "reason", "facts", "offer_label", "text_uz", "send_at")
    cards = []
    for c in out.get("scenarios", []):
        ex = c.get("example") or {}
        off = ex.get("offer") or {}
        h = c.get("home") or {}
        cards.append({**{k: c.get(k) for k in ("id", "goal", "title", "question", "groups", "result")},
                      "yours": {"guests": h.get("guests", c.get("guests")), "reachable": h.get("reachable", c.get("reachable")),
                                "money_30d": h.get("money_30d", c.get("money_30d"))},
                      "network_total": {k: c.get(k) for k in ("guests", "reachable", "money_30d")},
                      "example": {**{k: ex.get(k) for k in keep_ex},
                                  "offer": {k: off.get(k) for k in ("kind", "level", "product", "product_price",
                                                                    "offer_price", "gift_uzs", "ladder", "hold")
                                            if off.get(k) is not None}}})
    cov = next((c.get("coverage") for c in out.get("scenarios", []) if c.get("coverage")), None)
    act = [c for c in cards if c["goal"] not in ("taste_match", "away")]
    total = {"guests": sum(int(c["yours"]["guests"] or 0) for c in act),
             "money_30d": round(sum(float(c["yours"]["money_30d"] or 0) for c in act), -3),
             "on_hold": sum(int(c["yours"]["guests"] or 0) for c in cards if c["goal"] == "away"),
             "note": "the headline: guests to win back and money at stake per month, the same numbers as the app's "
                     "Today page (each guest counted once; students on the break are on_hold)"}
    return {**{k: out.get(k) for k in ("simulated", "restaurant", "as_of", "plan", "banner")}, "yours_total": total,
            "coverage": cov,
            "scenarios": cards, "note": "yours = this restaurant's own guests (quote these to the owner); "
                                        "network_total = all restaurants on the network (scenario 2 belongs to another "
                                        "restaurant); money_30d = the guests' usual monthly spend at stake; result = "
                                        "treated vs control in the simulated week after the network pilot plan; "
                                        "coverage = a stricter count: regulars already overdue by their own rhythm, and how many of those a scenario "
                                        "explains (scenario guests also include guests not overdue yet, so give coverage only "
                                        "when asked how much is explained)"}


@tool("delever_scenario_guests", "Guests found for one scenario, by money at stake: reason, facts and offer per guest.",
      {"scenario": {"type": "string", "description": "id (1, 2, 3, 12, 14, 16, 21) or goal (price_switch, taste_match, "
                                                     "network_gap, moved, big_table, dish_back, away)"},
       "limit": {"type": "integer", "description": "max guests, default 10"}}, ["scenario"])
def delever_scenario_guests(scenario: str, limit: int = 10):
    S, d = _need_network()
    return S.guests(d, scenario, limit)


@tool("delever_switch_card",
      "One guest here against elsewhere: orders, check, distance and discounts on both sides, the scenario that "
      "explains him, the reason, the offer, and his order timeline. Other restaurants are never named.",
      {"guest_ref": {"type": "string"}}, ["guest_ref"])
def delever_switch_card(guest_ref: str):
    S, d = _need_network()
    return S.switch_card(d, guest_ref)


@tool("delever_price_gap",
      "Home price per dish family against the cheapest price guests pay elsewhere (last 14 days, own channels), with "
      "the home price change and its date. Rivals are not named.")
def delever_price_gap():
    S, d = _need_network()
    return S.price_gap(d)
