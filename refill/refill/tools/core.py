"""Refill tools: pure functions with JSON schemas. Shared by the agent, the MCP server and REST."""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .. import db
from ..analytics import capacity, experiments, forecast, models, peak_shaving, planner
from ..analytics.guests import guest_features, segment
from ..config import CHANNELS, DISCOUNT_LEVELS, OUTREACH_CHANNELS, SKILLS_DIR, Guardrails
from .registry import tool

_fc_cache: dict = {}
_fc_lock = threading.Lock()


def _forecast_frame(days: int = 2) -> tuple[pd.DataFrame, dict, models.forecast.ForecastModel]:
    fm = models.forecast_model()
    as_of = models.today()
    key = (models.data_signature(), str(as_of.date()), days)
    with _fc_lock:
        if key in _fc_cache:
            return _fc_cache[key]
    hist = forecast.hourly_demand()
    fc = fm.predict(hist, as_of.date(), days=days)
    caps = capacity.capacities()
    fc = capacity.annotate(fc, caps)
    with _fc_lock:
        _fc_cache.clear()
        _fc_cache[key] = (fc, caps, fm)
    return fc, caps, fm


def _branch_names() -> dict[str, str]:
    return db.df("SELECT branch_id, name FROM branches").set_index("branch_id")["name"].to_dict()


# ------------------------------------------------------------------ read tools

@tool("get_overview", "Restaurant snapshot: branches, last 30 days orders and revenue, guest segments, model quality.")
def get_overview() -> dict:
    as_of = models.today()
    r = db.df("SELECT * FROM restaurants LIMIT 1").iloc[0].to_dict()
    o = db.df(
        """SELECT count(*) orders, sum(total_uzs) revenue, avg(subtotal_uzs) aov,
                  count(DISTINCT guest_ref) guests,
                  sum(CASE WHEN cancel_reason='overload' THEN 1 ELSE 0 END) lost_overload
           FROM orders WHERE created_at >= ?::TIMESTAMP - INTERVAL 30 DAY AND created_at < ?::TIMESTAMP""",
        [as_of, as_of]).iloc[0].to_dict()
    f = guest_features(as_of)
    seg = segment(f).value_counts().to_dict()
    fm = models.forecast_model()
    um = models.uplift_model()
    return {
        "restaurant": {"id": r["restaurant_id"], "name": r["name"], "source": r.get("source"),
                       "margin_floor_pct": r.get("margin_floor_pct")},
        "today": str(as_of.date()),
        "branches": _branch_names(),
        "last_30_days": {"orders": int(o["orders"]), "revenue_uzs": int(o["revenue"] or 0), "aov_uzs": int(o["aov"] or 0),
                         "active_guests": int(o["guests"]), "orders_lost_to_overload": int(o["lost_overload"] or 0)},
        "guests_total": int(len(f)), "segments": {k: int(v) for k, v in seg.items()},
        "models": {"forecast_wape_daily": {k: round(v, 3) for k, v in fm.wape.items() if k.endswith("_daily")},
                   "uplift": None if um is None else {"kind": um.kind, "control_rows": um.n_control,
                                                      "contacted_rows": um.n_treated}},
    }


@tool("forecast_quiet_slots",
      "Hourly demand forecast per branch with kitchen capacity, quiet slots (spare capacity to fill with offers)"
      " and peak-risk slots. Up to 7 days ahead.",
      {"days": {"type": "integer", "minimum": 1, "maximum": 7, "default": 2},
       "branch_id": {"type": "string", "description": "optional branch filter"},
       "include_hours": {"type": "boolean", "default": False, "description": "include the hourly series"}})
def forecast_quiet_slots(days: int = 2, branch_id: str | None = None, include_hours: bool = False) -> dict:
    fc, caps, fm = _forecast_frame(max(days, 2))
    fc = fc[fc.ts < pd.Timestamp(models.today()) + pd.Timedelta(days=days)]
    if branch_id:
        fc = fc[fc.branch_id == branch_id]
    s = capacity.slots(fc)
    names = _branch_names()
    daily = fc.groupby([fc.branch_id, fc.ts.dt.date])["forecast"].sum().round(0)
    out = {
        "as_of": str(models.today().date()),
        "daily_forecast": [{"branch_id": b, "branch": names.get(b, b), "day": str(d), "orders": int(v)}
                           for (b, d), v in daily.items()],
        "capacity": {b: {k: c[k] for k in ("capacity", "learned", "override", "lost_orders_recent")} for b, c in caps.items()},
        "quiet_slots": s["quiet"], "peak_slots": s["peaks"],
        "accuracy": {"wape_daily": {k: round(v, 3) for k, v in fm.wape.items() if k.endswith("_daily")},
                     "wape_hourly": round(fm.wape.get("all_hourly", float("nan")), 3)},
    }
    if include_hours:
        out["hours"] = [{"branch_id": r.branch_id, "ts": r.ts.isoformat(), "forecast": round(float(r.forecast), 1),
                         "lo": round(float(r.lo), 1), "hi": round(float(r.hi), 1), "capacity": int(r.capacity),
                         "quiet": bool(r.quiet), "peak": bool(r.peak)} for r in fc[fc.open].itertuples()]
    return out


@tool("guest_segments", "Guest counts by segment (active, sleeping, vip_at_risk, lost) with average return chance.")
def guest_segments() -> dict:
    f = planner.score_guests(models.today())
    g = f.groupby("segment").agg(guests=("guest_ref", "size"), avg_p_return_7d=("p0", "mean"),
                                 avg_recency_days=("recency_days", "mean"), avg_spend_180=("spend_180", "mean"))
    return {"as_of": str(models.today().date()),
            "segments": [{"segment": k, "guests": int(r.guests), "avg_p_return_7d": round(float(r.avg_p_return_7d), 3),
                          "avg_recency_days": round(float(r.avg_recency_days), 1), "avg_spend_180_uzs": int(r.avg_spend_180)}
                         for k, r in g.iterrows()]}


@tool("plan_campaign",
      "Plan a retention campaign: per guest offer (discount) + cheapest working channel, expected extra returns and"
      " profit after discounts, margin floor, legal send windows, 10% control group. Give budget_uzs OR bring_back_n.",
      {"goal": {"type": "string", "enum": list(planner.GOALS), "default": "sleeping"},
       "budget_uzs": {"type": "integer", "minimum": 0},
       "bring_back_n": {"type": "integer", "minimum": 1},
       "include_ltv": {"type": "boolean", "default": False, "description": "count future value of reactivated guests"},
       "max_discount_pct": {"type": "integer", "minimum": 0, "maximum": 25},
       "channels": {"type": "array", "items": {"type": "string", "enum": list(OUTREACH_CHANNELS)}},
       "control_share": {"type": "number", "minimum": 0.05, "maximum": 0.5}})
def plan_campaign(goal: str = "sleeping", budget_uzs: int | None = None, bring_back_n: int | None = None,
                  include_ltv: bool = False, max_discount_pct: int | None = None, channels: list[str] | None = None,
                  control_share: float | None = None) -> dict:
    fc, _, _ = _forecast_frame(2)
    quiet = capacity.slots(fc)["quiet"]
    req = planner.PlanRequest(goal=goal, budget_uzs=budget_uzs, bring_back_n=bring_back_n, include_ltv=include_ltv,
                              max_discount_pct=max_discount_pct, channels=tuple(c for c in (channels or OUTREACH_CHANNELS) if c in OUTREACH_CHANNELS),
                              control_share=control_share)
    p = planner.plan(req, quiet_slots=quiet)
    return planner.public(p) if "error" not in p else p


@tool("explain_guest", "Why Refill would (or would not) contact one guest: history, return chance, uplift per offer.",
      {"guest_ref": {"type": "string"}}, ["guest_ref"])
def explain_guest(guest_ref: str) -> dict:
    as_of = models.today()
    f = guest_features(as_of, [guest_ref])
    if f.empty:
        return {"error": "unknown guest"}
    prof = db.df("SELECT * FROM guests WHERE guest_ref = ?", [guest_ref]).iloc[0].to_dict()
    um = models.uplift_model()
    p0 = float(um.p0(f)[0]) if um else None
    table = []
    if um:
        for c in CHANNELS:
            for d in DISCOUNT_LEVELS:
                table.append({"channel": c, "discount_pct": d, "uplift": round(float(um.uplift(f, d, c, p0=np.array([p0]))[0]), 4)})
    row = f.iloc[0]
    return {"guest_ref": guest_ref, "segment": str(segment(f).iloc[0]),
            "history": {k: (round(float(row[k]), 2) if isinstance(row[k], (float, np.floating)) else int(row[k]))
                        for k in ("recency_days", "n_orders", "n_90", "avg_gap_days", "overdue", "aov", "promo_share")
                        if pd.notna(row[k])},
            "consent": {c: bool(prof.get(f"consent_{c}")) for c in CHANNELS},
            "language": prof.get("language"), "p_return_7d_no_contact": None if p0 is None else round(p0, 3),
            "uplift_by_action": sorted(table, key=lambda x: -x["uplift"])[:6]}


@tool("list_campaigns", "Past and running campaigns with status and whether they had a control group.")
def list_campaigns() -> dict:
    c = db.df("SELECT campaign_id, name, source, start_at, status, has_control FROM campaigns ORDER BY start_at DESC")
    return {"campaigns": c.assign(start_at=c.start_at.astype(str)).to_dict("records")}


@tool("campaign_results",
      "Real effect of a campaign vs its control group (95% bootstrap CI), per variant and channel; for campaigns"
      " without control: how many returns would have happened anyway and the wasted discount.",
      {"campaign_id": {"type": "string"}}, ["campaign_id"])
def campaign_results(campaign_id: str) -> dict:
    return experiments.measure(campaign_id)


@tool("refill_earned", "The 'Refill earned you' counter: real net effect of Refill campaigns after discounts, vs control.")
def refill_earned() -> dict:
    """Earlier campaigns measured against their own control (DuckDB) plus every quiet-hours / win-back run measured
    against the 5% global control (campaigns store)."""
    from ..campaigns import measure

    out = experiments.refill_earned()
    g = measure.public(measure.earned())
    out["global_control"] = g
    out["total_uzs"] = int(out["earned_uzs"] + g["incremental_margin_uzs"])
    return out


@tool("experiment_allocation", "Thompson sampling over discount levels: probability each is best, next test split.")
def experiment_allocation() -> dict:
    return experiments.thompson_allocation()


@tool("peak_shaving",
      "Plan to move excess peak demand to shoulder hours with pre-order offers: lost orders avoided, delivery time,"
      " cost. Default: the day with the biggest expected overload in the next 7 days.",
      {"day": {"type": "string", "description": "YYYY-MM-DD, optional"}})
def peak_shaving_plan(day: str | None = None) -> dict:
    fc, caps, fm = _forecast_frame(7)
    d = date.fromisoformat(day) if day else peak_shaving.best_day(fc, fm.dispersion)
    margin = float(db.scalar("SELECT sum(subtotal_uzs-cost_uzs-(SELECT max(courier_cost_uzs) FROM restaurants))"
                             "/sum(subtotal_uzs) FROM orders"))
    out = peak_shaving.plan(fc, fm.dispersion, d, models.today(), margin)
    for b in out["branches"]:
        b.pop("guest_refs", None)
    return out


@tool("debate_plan",
      "Growth vs CFO debate on a campaign at the owner's budget: Growth argues for more reach, CFO checks margin,"
      " cannibalization and message fatigue. Returns both views and the final plan.",
      {"goal": {"type": "string", "enum": list(planner.GOALS), "default": "sleeping"},
       "budget_uzs": {"type": "integer", "minimum": 0, "default": 1000000}})
def debate_plan(goal: str = "sleeping", budget_uzs: int = 1_000_000) -> dict:
    from ..agent.debate import debate

    fc, _, _ = _forecast_frame(2)
    quiet = capacity.slots(fc)["quiet"]
    base = planner.plan(planner.PlanRequest(goal=goal, budget_uzs=budget_uzs), quiet_slots=quiet)
    if "error" in base:
        return base
    sweet = max(base["sweet_spot"]["spend"], int(budget_uzs * 1.5))
    growth = planner.plan(planner.PlanRequest(goal=goal, budget_uzs=sweet, include_ltv=True), quiet_slots=quiet)
    return debate(base, growth)


@tool("morning_brief",
      "Today's morning brief for the owner (Uzbek): forecast, quiet and peak slots, sleeping guests, the proposed"
      " campaign with expected profit, the CFO check, and the 'Refill earned you' counter. Creates a pending approval.",
      {"budget_uzs": {"type": "integer", "minimum": 0, "default": 1000000},
       "goal": {"type": "string", "enum": list(planner.GOALS), "default": "sleeping"}})
def morning_brief(budget_uzs: int = 1_000_000, goal: str = "sleeping") -> dict:
    from ..bot.brief import build_brief

    b = build_brief(budget_uzs=budget_uzs, goal=goal, use_llm=False)
    return {k: v for k, v in b.items() if k != "plan"}


@tool("pending_approvals", "Actions waiting for the owner's approval.")
def pending_approvals() -> dict:
    from ..agent import approval

    return {"pending": approval.pending()}


@tool("list_skills", "Playbooks the agent can follow (morning_brief, bring_back_n, vip_at_risk, ...).")
def list_skills() -> dict:
    out = []
    for p in sorted(SKILLS_DIR.glob("*.md")):
        first = p.read_text(encoding="utf-8").splitlines()
        desc = next((l.removeprefix("description:").strip() for l in first if l.startswith("description:")), "")
        out.append({"name": p.stem, "description": desc})
    return {"skills": out}


@tool("load_skill", "Read one playbook in full before following it.", {"name": {"type": "string"}}, ["name"])
def load_skill(name: str) -> dict:
    p = SKILLS_DIR / f"{name}.md"
    if not p.exists() or p.parent != SKILLS_DIR:
        return {"error": "unknown skill"}
    return {"name": name, "content": p.read_text(encoding="utf-8")}


@tool("guardrails", "The owner's hard limits: margin floor, max discount, daily budget cap, SMS/call window, caps.")
def guardrails() -> dict:
    g = Guardrails()
    floor = db.scalar("SELECT margin_floor_pct FROM restaurants LIMIT 1")
    return {"margin_floor_pct": floor or g.margin_floor_pct, "max_discount_pct": g.max_discount_pct,
            "daily_budget_cap_uzs": g.daily_budget_cap_uzs, "promo_contacts_per_guest_per_7d": g.weekly_contacts_per_guest,
            "sms_call_window_tashkent": f"{g.sms_call_window[0]:02d}:00-{g.sms_call_window[1]:02d}:00",
            "control_share": g.control_share, "dry_run": g.dry_run}


# ------------------------------------------------------------------ write tools (approval gate)

@tool("request_campaign_launch",
      "Ask the owner to approve launching a planned campaign. Does NOT send anything by itself.",
      {"plan_id": {"type": "string"}, "note": {"type": "string"}}, ["plan_id"], kind="write")
def request_campaign_launch(plan_id: str, note: str = "") -> dict:
    from ..agent import approval

    p = planner.load_plan(plan_id)
    e = p["expected"]
    if e["spend_uzs"] > Guardrails().daily_budget_cap_uzs:
        return {"error": f"plan spend {e['spend_uzs']} exceeds the daily budget cap"}
    summary = (f"{p['contacted']} mehmon (+{p['control']} nazorat), kutilgan +{e['returns']} qaytish,"
               f" xarajat {e['spend_uzs']:,} so'm, foyda {e['profit_uzs']:,} so'm".replace(",", " "))
    return approval.request("launch_campaign", summary + (f". {note}" if note else ""), {"plan_id": plan_id})


@tool("request_capacity_override", "Ask the owner/manager to set a branch's kitchen capacity (orders per hour).",
      {"branch_id": {"type": "string"}, "capacity": {"type": "integer", "minimum": 1}}, ["branch_id", "capacity"],
      kind="write")
def request_capacity_override(branch_id: str, capacity: int) -> dict:
    from ..agent import approval

    return approval.request("capacity_override", f"{branch_id}: capacity {capacity}/hour",
                            {"branch_id": branch_id, "capacity": capacity})


@tool("quiet_hours_plan",
      "Fill the quiet hours: forecast today's/tomorrow's hourly orders per branch vs kitchen capacity, pick the quiet "
      "slot, choose branch-area guests whose habits fit the slot and who are discount-sensitive (uplift model: "
      "high/medium/none), size a time-limited discount or free dish under the margin floor and budget, channel cascade "
      "push -> Telegram -> SMS with the weekly frequency cap, local + 5% global control. Returns per-branch brief "
      "lines, expected incremental orders and margin, cannibalization, sample offer texts (nothing is sent).",
      {"day": {"type": "string", "description": "today | tomorrow | YYYY-MM-DD", "default": "tomorrow"},
       "budget_uzs": {"type": "integer", "default": 1_000_000},
       "branch_id": {"type": "string", "description": "optional: one branch"},
       "max_discount_pct": {"type": "integer"}})
def quiet_hours_plan(day: str = "tomorrow", budget_uzs: int = 1_000_000, branch_id: str | None = None,
                     max_discount_pct: int | None = None) -> dict:
    from ..quiet import report as qreport
    from ..quiet.plan import QuietParams, plan, public

    p = plan(QuietParams(day=day, budget_uzs=int(budget_uzs), branches=(branch_id,) if branch_id else None,
                         max_discount_pct=max_discount_pct))
    if "error" in p:
        return p
    out = public(p, sample=4)
    out.pop("assumptions", None)
    for b in out.get("branches", []):
        b.pop("curve", None)
    return out | {"brief_lines": qreport.brief_lines(p), "brief_lines_en": qreport.brief_lines(p, "en")}


@tool("request_quiet_hours_launch",
      "Ask the owner to approve sending a quiet-hours plan (by plan_id from quiet_hours_plan). Creates an approval "
      "only; the offers go out (dry-run unless REFILL_DRY_RUN=0) after the owner taps Approve.",
      {"plan_id": {"type": "string"}}, ["plan_id"], kind="write")
def request_quiet_hours_launch(plan_id: str) -> dict:
    from ..agent import approval
    from ..quiet.plan import load

    try:
        p = load(plan_id)
    except FileNotFoundError:
        return {"error": f"unknown plan_id {plan_id}"}
    e = p["expected"]
    return approval.request("launch_quiet_hours",
                            f"Bo'sh soatlar {p['day']}: {e['offers']} taklif, kutilgan +{e['incremental_orders']:.0f} "
                            f"buyurtma, xarajat {e['spend_uzs']:,} so'm", {"plan_id": plan_id})


@tool("quiet_hours_results",
      "Results of the latest quiet-hours run vs its control groups: incremental orders in the slot and over the day, "
      "cannibalization (orders moved from other hours), incremental margin after discounts, guardrail (margin of "
      "campaign orders vs the floor), by sensitivity tier and branch, vs the 5% global control.")
def quiet_hours_results() -> dict:
    from ..campaigns import measure
    from ..campaigns import store as cstore
    from ..quiet.plan import KIND

    run = cstore.latest(KIND)
    if not run:
        return {"error": "no quiet-hours run yet: plan with quiet_hours_plan, then approve"}
    s = run["summary"]
    return measure.public({"run_id": run["run_id"], "day": s.get("day"), "sent": s.get("sent"),
                           "dry_run": s.get("dry_run"), "simulated": s.get("simulated"),
                           "results": s.get("results"), "truth": s.get("truth")})


@tool("winback_summary",
      "The latest win-back run: lapsed guests by their own rhythm, SMS with a promo code vs local and 5% global "
      "control, return rate per segment (abrupt / fading), incremental returns and margin, cost per returned guest, "
      "guardrail (margin of campaign orders vs the floor).")
def winback_summary() -> dict:
    from ..winback import report

    rep = report.build()
    if not rep["summary"]:
        return {"error": "no win-back run yet (`uv run refill winback`)"}
    s = rep["summary"]
    return {"run_id": rep["run_id"], "funnel": rep["funnel"], "rates": s.get("rates"), "results": rep["results"],
            "control": s.get("control"), "excluded": s.get("excluded"), "truth": rep.get("truth"),
            "dry_run": s.get("dry_run"), "simulated": s.get("simulated")}


@tool("campaign_review",
      "Review every Refill campaign run (quiet hours, win-back): local control result with 95% interval, whether the "
      "local control is still needed or the effect is proven (sample-size rule), guardrail margin, and the 'Refill "
      "earned you' total vs the 5% global control.")
def campaign_review() -> dict:
    from ..campaigns import controls, measure
    from ..campaigns import store as cstore

    runs = []
    for r in cstore.runs()[-12:]:
        s = r["summary"] or {}
        loc = (s.get("results") or {}).get("local") or {}
        runs.append({"run_id": r["run_id"], "kind": r["kind"], "title": s.get("title"), "created_at": r["created_at"],
                     "uplift_pp": loc.get("uplift_pp"), "uplift_ci95_pp": loc.get("uplift_ci95_pp"),
                     "incremental_orders": (loc.get("incremental_orders") or {}).get("value"),
                     "incremental_margin_uzs": (loc.get("incremental_margin_uzs") or {}).get("value"),
                     "guardrail": loc.get("guardrail"), "control_rule": (s.get("control") or (s.get("plan") or {})
                                                                           .get("control") or {}).get("rule"),
                     "simulated": s.get("simulated")})
    kinds = sorted({r["kind"] for r in runs})
    return {"runs": runs, "local_control_next": {k: controls.local_control(k, 1000) | {"evidence": controls.evidence(k)}
                                                 for k in kinds},
            "earned_global_control": measure.public(measure.earned())}


# proof layer: proof_at_your_size, model_validation, guest_rhythm (refill/validation/tools.py)
from ..validation import tools as _proof_tools  # noqa: E402,F401
# real Delever data: delever_status, delever_patterns, delever_plan_offers, ... (refill/tools/delever_tools.py)
from . import delever_tools as _delever_tools  # noqa: E402,F401
