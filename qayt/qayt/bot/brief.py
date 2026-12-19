"""Morning brief (Uzbek, Latin script) built from analytics. The LLM only adds commentary when available."""
from __future__ import annotations

from datetime import date

from .. import db
from ..analytics import capacity, experiments, models, peak_shaving, planner
from ..agent.debate import debate

WEEKDAYS = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
CH_UZ = {"push": "Push", "telegram": "Telegram", "sms": "SMS", "call": "Qo'ng'iroq"}


def n(x) -> str:
    return f"{int(round(x)):,}".replace(",", " ")


def mln(x) -> str:
    v = x / 1_000_000
    s = f"{v:.1f}".replace(".", ",")
    return f"{'+' if x > 0 else ''}{s} mln"


def uz_date(d: date) -> str:
    return f"{d.day}-{MONTHS[d.month - 1]}, {WEEKDAYS[d.weekday()]}"


def build_brief(budget_uzs: int = 1_000_000, goal: str = "sleeping", use_llm: bool = False,
                create_approval: bool = True) -> dict:
    from ..tools import core

    as_of = models.today()
    rest = db.df("SELECT name FROM restaurants LIMIT 1").name[0].replace(" (demo)", "")
    names = core._branch_names()
    fc, caps, fm = core._forecast_frame(7)
    today_fc = fc[fc.ts.dt.date == as_of.date()]
    sl = capacity.slots(today_fc)
    daily = today_fc.groupby("branch_id")["forecast"].sum()

    quiet = sl["quiet"]
    best_q = sorted([q for q in quiet if q["hours"] >= 2], key=lambda q: -q["spare_orders"])
    q_line = None
    if best_q:
        top = best_q[0]
        same = [q for q in best_q if q["from"] == top["from"] and q["to"] == top["to"]]
        spare = sum(q["spare_orders"] for q in same)
        util = sum(q["avg_util"] for q in same) / len(same)
        q_line = f"🟢 Bo'sh soatlar: {top['from']}–{top['to']} (yuklama ~{int(util * 100)}%) — taklif uchun ~{n(spare)} bo'sh joy"
    peaks = sl["peaks"]
    p_lines = []
    for p in sorted(peaks, key=lambda p: -p["max_util"])[:2]:
        p_lines.append(f"🔴 Tig'iz: {p['from']}–{p['to']} {names.get(p['branch_id'], p['branch_id'])} ({int(p['max_util'] * 100)}%)")

    shave = None
    if peaks:
        margin = float(db.scalar("SELECT sum(subtotal_uzs-cost_uzs-(SELECT max(courier_cost_uzs) FROM restaurants))"
                                 "/sum(subtotal_uzs) FROM orders"))
        shave = peak_shaving.plan(fc, fm.dispersion, as_of.date(), as_of, margin)
        t = shave["totals"]
        if t["shifted"] >= 1:
            p_lines.append(f"   ↳ {n(t['guests'])} mehmonga oldindan buyurtma taklifi: ~{t['shifted']:.0f} buyurtma"
                           f" tig'izdan oldinga suriladi, ~{t['lost_avoided']:.0f} yo'qotish oldi olinadi")

    quiet_all = capacity.slots(fc[fc.ts.dt.date <= as_of.date()])["quiet"]
    base = planner.plan(planner.PlanRequest(goal=goal, budget_uzs=budget_uzs), quiet_slots=quiet_all)
    if "error" in base:
        return {"text": f"Reja tuzib bo'lmadi: {base['error']}", "error": base["error"]}
    growth = planner.plan(planner.PlanRequest(goal=goal, budget_uzs=max(base["sweet_spot"]["spend"], int(budget_uzs * 1.5)),
                                              include_ltv=True), quiet_slots=quiet_all)
    deb = debate(base, growth)
    e = base["expected"]
    seg_n = base["candidates"]
    earned = experiments.qayt_earned()
    past = [c for c in core.list_campaigns()["campaigns"] if c["source"] == "history" and not c["has_control"]]
    waste_line = None
    if past:
        w = experiments.measure(past[0]["campaign_id"])
        waste_line = (f"⚠️ «{w['name']}»: {n(w['claimed_returns'])} «qaytgan»dan ~{n(w['would_have_returned_anyway'])} tasi"
                      f" baribir kelardi — {mln(w['wasted_discount_uzs']).lstrip('+')} so'm chegirma behuda ketgan.")

    ch = " · ".join(f"{CH_UZ[c]} {n(v['guests'])}" for c, v in sorted(base["by_channel"].items(), key=lambda kv: -kv[1]["guests"]))
    disc = ", ".join(f"{d}% — {n(c)}" for d, c in base["by_discount"].items())
    branches_line = " · ".join(f"{names.get(b, b)} {n(v)}" for b, v in daily.sort_values(ascending=False).items())
    goal_uz = {"sleeping": "Uxlab qolgan mehmonlar (21–120 kun)", "vip_at_risk": "Ketib qolayotgan VIP mehmonlar",
               "second_order": "Bir marta buyurtma berganlar", "lost": "Yo'qolgan mehmonlar (120–240 kun)",
               "all": "Barcha mehmonlar (7+ kun)",
               "service_recovery": "Buyurtmasi kechikkan yoki bekor bo'lgan mehmonlar"}.get(goal, goal)
    cfo_bad = [c for c in deb["cfo"]["checks"] if not c["ok"]]
    lines = [
        f"☀️ Xayrli tong! {rest} — {uz_date(as_of.date())}",
        "",
        f"📈 Bugun prognoz: ~{n(daily.sum())} buyurtma ({branches_line})",
    ]
    if q_line:
        lines.append(q_line)
    lines += p_lines
    lines += [
        "",
        f"😴 {goal_uz}: {n(seg_n)}",
        f"🎯 Reja ({n(budget_uzs)} so'm):",
        f" • {n(base['contacted'])} mehmonga taklif, {n(base['control'])} tasi nazorat guruhida",
        f" • Kutilgan: +{n(e['returns'])} qo'shimcha qaytish, sof foyda {mln(e['profit_uzs'])} so'm",
        f" • Kanallar: {ch}",
        f" • Chegirma: {disc} (marja ≥{int(base['margin_floor_pct'] * 100)}%)",
        f"💬 CFO: {'reja tasdiqlandi' if not cfo_bad else 'ehtiyot — ' + ', '.join(c['name'] for c in cfo_bad)}."
        f" Baribir keladiganlar ~{n(e['returns_anyway'])} — ularga chegirma bermaymiz.",
        f"🚀 Growth: byudjet {mln(growth['expected']['spend_uzs']).lstrip('+')} so'm bo'lsa, +{n(growth['expected']['returns'])} qaytish."
        f" Eng samarali nuqta: {mln(base['sweet_spot']['spend']).lstrip('+')} so'm.",
        "",
        f"💰 Qayt sizga topib berdi: {mln(earned['earned_uzs'])} so'm (nazorat guruhiga nisbatan, chegirmalardan keyin)",
    ]
    if waste_line:
        lines.append(waste_line)
    commentary = None
    if use_llm:
        from ..agent.harness import Agent, AgentUnavailable
        from ..agent.log import log_event

        try:
            commentary = Agent().brief_commentary(base, growth, deb)
        except AgentUnavailable as ex:  # LLM is optional: the brief is complete without it
            log_event("brief_llm_skipped", {"reason": str(ex)})
        except Exception as ex:
            log_event("brief_llm_failed", {"error": repr(ex)})
    if commentary:
        lines += ["", f"🤖 {commentary}"]
    approval_id = None
    if create_approval:
        from ..tools.core import request_campaign_launch

        ap = request_campaign_launch(base["plan_id"], note="ertalabki brif")
        approval_id = ap.get("approval_id")
    return {
        "text": "\n".join(lines), "plan_id": base["plan_id"], "approval_id": approval_id, "as_of": str(as_of.date()),
        "expected": e, "debate": {"cfo": deb["cfo"], "growth": deb["growth"]["points"]},
        "earned_uzs": earned["earned_uzs"], "peak_shaving": None if not shave else shave["totals"],
        "plan": base,
    }
