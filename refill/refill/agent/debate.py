"""Growth vs CFO debate over a plan.

The numbers come from analytics (deterministic). The LLM, when available, only argues in words;
without it, a rule-based debate is produced from the same numbers. The owner sees both and the final plan.
"""
from __future__ import annotations

from ..analytics import planner


def _fmt(x: float | int | None) -> str:
    if x is None:
        return "-"
    return f"{int(round(x)):,}".replace(",", " ")


def debate(base: dict, growth: dict | None = None) -> dict:
    """base: the plan at the owner's budget (CFO view, no LTV). growth: same goal at the sweet spot with LTV."""
    e = base["expected"]
    checks = []
    anyway_share = e["returns_anyway"] / max(e["returns_anyway"] + e["returns"], 1e-9)
    cannibal = e["discount_cost_uzs"] * (e["returns_anyway"] / max(e["returns_anyway"] + e["returns"], 1e-9))
    checks.append({"name": "margin_floor", "ok": True,
                   "text": f"Har bir taklif marja chegarasidan ({int(base['margin_floor_pct'] * 100)}%) past tushmaydi;"
                           f" {base['floor_limited_guests']} mehmonga chegirma kamaytirildi."})
    checks.append({"name": "cannibalization", "ok": anyway_share < 0.75,
                   "text": f"Kontakt qilinganlardan ~{_fmt(e['returns_anyway'])} tasi baribir kelardi; ularga ketadigan chegirma"
                           f" ~{_fmt(cannibal)} so'm. Shuning uchun faol mehmonlarga chegirma bermaymiz."})
    sms = base["by_channel"].get("sms", {}).get("guests", 0) + base["by_channel"].get("call", {}).get("guests", 0)
    checks.append({"name": "message_fatigue", "ok": base["fatigued_guests"] == 0,
                   "text": f"7 kun ichida xabar olganlar chiqarildi; 30 kunda 2+ xabar olganlar: {base['fatigued_guests']}."
                           f" Pullik kanal (SMS/qo'ng'iroq): {sms} ta."})
    checks.append({"name": "measurement", "ok": base["control"] > 0,
                   "text": f"Nazorat guruhi: {base['control']} mehmon ({int(base['control_share'] * 100)}%) — haqiqiy samarani o'lchaymiz."})
    roi_ok = (e.get("roi") or 0) > 0.5
    checks.append({"name": "payback", "ok": roi_ok,
                   "text": f"Kutilgan sof foyda {_fmt(e['profit_uzs'])} so'm, xarajat {_fmt(e['spend_uzs'])} so'm (ROI {e.get('roi')})."})
    growth_text = []
    if growth and "expected" in growth:
        ge = growth["expected"]
        growth_text = [
            f"Byudjetni {_fmt(growth['expected']['spend_uzs'])} so'mgacha oshirsak, +{_fmt(ge['returns'])} mehmon qaytadi"
            f" (hozir +{_fmt(e['returns'])}).",
            "Qaytgan mehmonning keyingi 90 kunlik buyurtmalari ham hisobga olinsa, foyda yanada katta.",
            f"Eng samarali nuqta (sweet spot): {_fmt(base['sweet_spot']['spend'])} so'm.",
        ]
    else:
        growth_text = [f"Eng samarali nuqta (sweet spot): {_fmt(base['sweet_spot']['spend'])} so'm,"
                       f" +{_fmt(base['sweet_spot']['returns'])} mehmon."]
    failed = [c for c in checks if not c["ok"]]
    verdict = ("CFO: reja tasdiqlandi." if not failed else
               "CFO: ehtiyot bo'ling — " + "; ".join(c["name"] for c in failed))
    return {
        "growth": {"role": "Growth", "points": growth_text,
                   "proposal": None if not growth else planner.public(growth, 0) | {"curve": None}},
        "cfo": {"role": "CFO", "checks": checks, "verdict": verdict},
        "final": {"plan_id": base["plan_id"], "contacted": base["contacted"], "control": base["control"],
                  "expected": e, "reason": "CFO rules: owner's budget, no LTV in profit, margin floor, control group"},
    }
