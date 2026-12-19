"""Quiet-hours text: the morning-brief line (Uzbek / English) and the report after a run."""
from __future__ import annotations

WHEN_UZ = {"today": "Bugun", "tomorrow": "Ertaga"}
WHEN_EN = {"today": "Today", "tomorrow": "Tomorrow"}
TIER_UZ = {"high": "yuqori", "medium": "o'rta", "none": "yo'q"}
CH_UZ = {"push": "push", "telegram": "Telegram", "sms": "SMS"}


def n(x) -> str:
    return "—" if x is None else f"{int(round(x)):,}".replace(",", " ")


def mln(x, sign: bool = True) -> str:
    if x is None:
        return "—"
    v = x / 1_000_000
    s = f"{abs(v):.1f}".replace(".", ",")
    return f"{('+' if x > 0 else '−') if sign and abs(x) >= 50_000 else ''}{s} mln"


def pp(x) -> str:
    return "—" if x is None else f"{x:+.1f}".replace(".", ",") + " pp"


def pct(x) -> str:
    return "—" if x is None else f"{100 * x:.1f}%".replace(".", ",")


def _ci(ci, money=False) -> str:
    if not ci:
        return ""
    f = (lambda v: mln(v)) if money else (lambda v: f"{v:+.1f}".replace(".", ","))
    return f" [95%: {f(ci[0])} … {f(ci[1])}]"


def control_uz(c: dict) -> str:
    """The local-control rule in Uzbek (Mindbox: 50/50 small segment, 90/10 large, off once the effect is proven)."""
    rule = c.get("rule")
    if rule == "proven":
        ev = c.get("evidence") or {}
        return (f"samara isbotlangan ({ev.get('runs')} ta kampaniya, {n(ev.get('guests'))} mehmon, "
                f"{pp(ev.get('lift_pp'))}): lokal nazorat o'chirildi, global 5% nazorat o'lchashda davom etadi")
    if rule == "owner":
        return f"lokal nazorat ulushini egasi belgilagan: {c.get('share', 0):.0%}"
    if rule == "small_segment":
        return "kichik segment (<2 000) → 50/50 lokal nazorat"
    if rule == "large_segment":
        return "katta segment → 90/10 lokal nazorat"
    return str(c.get("reason", ""))


def brief_lines(p: dict, lang: str = "uz", max_branches: int = 3) -> list[str]:
    """'Tomorrow 15:00-18:00 Chilonzor is at 31% load: send 420 offers, expected +38 orders, +1.9M so'm margin.'"""
    if not p or "error" in p:
        return []
    out = []
    w = (WHEN_UZ if lang == "uz" else WHEN_EN).get(p.get("when"), p.get("day"))
    for b in [x for x in p["branches"] if x["offers"] > 0][:max_branches]:
        if lang == "uz":
            out.append(f"{w} {b['slot'].replace('-', '–')} {b['branch']} ~{round(100 * b['util_before'])}% yuklamada: "
                       f"{n(b['offers'])} ta taklif, kutilgan +{b['expected_incremental_orders']:.0f} buyurtma, "
                       f"{mln(b['expected_margin_uzs'])} so'm marja")
        else:
            out.append(f"{w} {b['slot']} {b['branch']} is at {round(100 * b['util_before'])}% load: send "
                       f"{b['offers']:,} offers, expected +{b['expected_incremental_orders']:.0f} orders, "
                       f"{'+' if b['expected_margin_uzs'] >= 0 else ''}{b['expected_margin_uzs'] / 1e6:.1f}M so'm margin")
    return out


def plan_text(p: dict) -> str:
    if "error" in p:
        return f"Bo'sh soatlar rejasi tuzilmadi: {p['error']}"
    e = p["expected"]
    c = p["control"]
    lines = [f"🟢 Bo'sh soatlarni to'ldirish — {p['restaurant']}, {p['day']} ({WHEN_UZ.get(p['when'], p['day']).lower()})"]
    lines += ["  " + x for x in brief_lines(p)]
    for b, why in (p.get("blocked_branches") or {}).items():
        lines.append(f"  {b}: taklif yo'q ({why})")
    lines.append("")
    lines.append(f"Kim: {n(p['candidates'])} mehmon filial hududida; chegirmaga sezgirlik (uplift modeli): "
                 f"yuqori {n(p['by_tier'].get('high'))}, o'rta {n(p['by_tier'].get('medium'))}, "
                 f"yo'q {n(p['by_tier'].get('none'))}")
    lines.append(f"Taklif: {n(e['offers'])} mehmonga (" + ", ".join(
        f"{CH_UZ.get(k, k)} {n(v)}" for k, v in p["by_channel"].items()) + "); " + ", ".join(
        (f"-{k}% {n(v)}" for k, v in p["by_discount"].items())) +
        (f", sovg'a taom {n(p['by_offer'].get('gift'))}" if p["by_offer"].get("gift") else "") +
        f"; marja ≥{round(100 * p['margin_floor_pct'])}%")
    lines.append(f"Kutilgan: +{e['incremental_orders']:.0f} qo'shimcha buyurtma, slotda +{e['slot_orders']:.0f} "
                 f"(shundan ~{e['cannibalized_orders']:.0f} boshqa soatdan ko'chadi), xarajat {mln(e['spend_uzs'], False)} so'm, "
                 f"marja {mln(e['margin_uzs'])} so'm")
    lines.append(f"Chegirmaga sezgir emas yoki baribir buyurtma beradi: {n(p['would_order_anyway'])} mehmon — chegirma "
                 f"olmaydi; hammaga −15% bilan solishtirganda ~{mln(p['margin_saved_uzs'], False)} so'm tejaldi")
    lines.append(f"Nazorat: {control_uz(c)}; lokal nazorat {n(c['local_control'])}, global 5% nazorat "
                 f"{n(c['global_control'])}. Chastota: haftasiga ≤2 xabar, ≤1 SMS.")
    return "\n".join(lines)


def results_text(s: dict) -> str:
    p = s["plan"]
    res = s.get("results") or {}
    lines = [plan_text(p), ""]
    if res.get("pending"):
        lines.append(f"Natija: kutilmoqda ({res['pending']})")
        return "\n".join(lines)
    loc = res.get("local") or {}
    mode = "dry-run, simulyator" if s.get("simulated") else "dry-run"
    lines.append(f"📊 Natija ({mode}; {n(s['sent'])} taklif yuborildi deb belgilandi, hech narsa yuborilmadi):")
    if loc.get("primary"):
        io, im = loc["incremental_orders"], loc["incremental_margin_uzs"]
        lines.append(f"  Taklif olganlar {pct(loc['order_rate_treated'])} vs lokal nazorat {pct(loc['order_rate_control'])} "
                     f"= {pp(loc['uplift_pp'])}{_ci(loc['uplift_ci95_pp'])}")
        lines.append(f"  Qo'shimcha buyurtma: +{io['value']:.0f}{_ci(io['ci95'])}; slotda +{loc['slot_orders_extra']['value']:.0f}, "
                     f"kannibalizatsiya {loc['cannibalized_orders']['value']:.0f} (boshqa soatdan to'liq narxda ko'chgan)")
        lines.append(f"  Qo'shimcha marja (chegirma va kanal xarajatidan keyin): {mln(im['value'])} so'm"
                     f"{_ci(im['ci95'], money=True)}")
    elif loc:
        lines.append("  Bu safar lokal nazorat yo'q (samara oldin isbotlangan): global 5% nazoratga qarang")
    gr = loc.get("guardrail") or {}
    if gr.get("margin_pct") is not None:
        lines.append(f"  Kampaniya buyurtmalari marjasi: {pct(gr['margin_pct'])} (chegara {gr['floor_pct']:.0%}) "
                     f"{'✅' if gr['ok'] else '⚠️ chegaradan past'}")
    for t, x in (res.get("by_tier") or {}).items():
        lines.append(f"  Sezgirlik {TIER_UZ[t]}: {pp(x['uplift_pp'])}{_ci(x['uplift_ci95_pp'])} (n={x['treated']}+{x['control']})")
    gl = res.get("global") or {}
    if gl:
        io = gl["incremental_orders"]
        lines.append(f"  Global 5% nazoratga nisbatan: {io['value']:+.0f} buyurtma{_ci(io.get('ci95'))}, "
                     f"{mln(gl['incremental_margin_uzs']['value'])} so'm (n={gl['targeted']} vs {gl['global_control']}; "
                     "kichik nazorat — keng oraliq)")
    tr = s.get("truth")
    if tr and tr.get("measured_uplift_pp") is not None:
        lines.append(f"✅ Isbot (simulyator haqiqati): haqiqiy o'sish {pp(tr['true_uplift_pp'])}, o'lchangan "
                     f"{pp(tr['measured_uplift_pp'])} — haqiqat 95% oraliq "
                     f"{'ichida' if tr['true_inside_ci'] else 'tashqarisida'}")
    return "\n".join(lines)
