"""The win-back report for managers (Telegram, console, dashboard): lapsed guests -> SMS vs control groups -> results.

Built from the latest win-back run in the campaigns store. The "why guests left" interview report was removed in the
Mindbox pivot.
"""
from __future__ import annotations

import httpx

from ..campaigns import measure
from ..campaigns import store as cstore
from ..config import env

KIND = "winback"


def _n(x) -> str:
    return f"{int(round(x)):,}".replace(",", " ") if x is not None else "—"


def _pp(x) -> str:
    return f"{x:+.1f}".replace(".", ",") + " pp" if x is not None else "—"


def _pct(x) -> str:
    return f"{100 * x:.1f}%".replace(".", ",") if x is not None else "—"


def _mln(x) -> str:
    return "—" if x is None else f"{x / 1e6:+.1f}".replace(".", ",") + " mln"


def build(run_id: str | None = None) -> dict:
    run = cstore.get(run_id) if run_id else cstore.latest(KIND)
    summary = (run or {}).get("summary") or {}
    rates = summary.get("rates") or {}
    a = rates.get("all") or {}
    res = summary.get("results") or {}
    funnel = {
        "lapsed": (summary.get("lapsed") or {}).get("total"),
        "sms": (summary.get("control") or {}).get("treated"),
        "control": (summary.get("control") or {}).get("local_control"),
        "global_control": (summary.get("control") or {}).get("global_control"),
        "returned_rate": a.get("treated_rate"), "control_rate": a.get("control_rate"), "lift_pp": a.get("lift_pp"),
    }
    sample = []
    if run:
        for g in cstore.run_guests(run["run_id"], "treated")[:6]:
            sample.append({"guest_ref": g["guest_ref"], "segment": g.get("segment"), "discount_pct": g.get("discount_pct"),
                           "language": g.get("language"), "message": g.get("message"),
                           "promo_code": g.get("promo_code"), "returned": g.get("returned")})
    return {"run_id": (run or {}).get("run_id"), "summary": measure.public(summary), "funnel": funnel,
            "results": measure.public(res), "truth": summary.get("truth"), "sample_messages": sample}


def text(rep: dict | None = None) -> str:
    rep = rep or build()
    s = rep["summary"]
    if not s:
        return "Hali win-back natijasi yo'q: `uv run refill winback` ni ishga tushiring."
    f = rep["funnel"]
    lines = []
    mode = "dry-run, simulyator" if s.get("simulated") else ("dry-run" if s.get("dry_run") else "jonli")
    lines.append(f"🔁 Win-back: uxlab qolgan mehmonlarni qaytarish — {s.get('restaurant', '')} ({s.get('as_of', '')}, {mode})")
    lines.append("")
    c = s.get("control") or {}
    lines.append(f"  {_n(f['lapsed'])} uxlab qolgan (o'z ritmidan 3x+ kech) → {_n(f['sms'])} SMS + "
                 f"{_n(f['control'])} lokal nazorat + {_n(f['global_control'])} global 5% nazorat")
    ex = s.get("excluded") or {}
    if ex.get("frequency_cap"):
        lines.append(f"  chastota limiti (haftasiga ≤1 SMS): {_n(ex['frequency_cap'])} mehmon bu hafta xabar olmaydi")
    if f["lift_pp"] is not None:
        lines.append(f"  → {s.get('window_days', 7)} kunda qaytdi {_pct(f['returned_rate'])} "
                     f"(nazorat {_pct(f['control_rate'])}, {_pp(f['lift_pp'])})")
    rates = s.get("rates") or {}
    if (rates.get("abrupt") or {}).get("lift_pp") is not None and (rates.get("fading") or {}).get("lift_pp") is not None:
        lines.append("")
        lines.append("Kupon segmentlar bo'yicha (o'lchangan, taxmin emas):")
        for seg, name in (("abrupt", "keskin to'xtagan"), ("fading", "asta so'ngan")):
            r = rates[seg]
            lines.append(f"  {name}: {_pct(r['treated_rate'])} vs nazorat {_pct(r['control_rate'])} "
                         f"= {_pp(r['lift_pp'])} [90% CI {_pp(r['ci90_pp'][0])[:-3]} … {_pp(r['ci90_pp'][1])}], "
                         f"n={r['treated']}+{r['control']}")
        d = rates.get("segment_difference")
        if d:
            verdict = "farq ishonchli" if d["significant"] else "farq hali ishonchsiz (ko'proq mehmon kerak)"
            lines.append(f"  farq (asta − keskin): {_pp(d['fading_minus_abrupt_pp'])} → {verdict}")
    loc = (rep.get("results") or {}).get("local") or {}
    if loc.get("incremental_orders"):
        io, im = loc["incremental_orders"], loc["incremental_margin_uzs"]
        lines.append("")
        lines.append(f"Qo'shimcha qaytgan mehmonlar: {_n(io['value'])} [95%: {_n(io['ci95'][0])} … {_n(io['ci95'][1])}], "
                     f"marja {_mln(im['value'])} so'm (chegirma va SMS xarajatidan keyin)")
    elif loc.get("note"):
        lines.append("  lokal nazorat yo'q (samara oldin isbotlangan): global nazoratga qarang")
    gr = loc.get("guardrail") or {}
    if gr.get("margin_pct") is not None:
        lines.append(f"Kampaniya buyurtmalari marjasi: {_pct(gr['margin_pct'])} (chegara {gr['floor_pct']:.0%}) "
                     f"{'✅' if gr['ok'] else '⚠️ chegaradan past'}")
    a = rates.get("all") or {}
    if a:
        lines.append(f"Qaytgan mehmon narxi: {_n(a.get('cost_per_returned_uzs'))} so'm; "
                     f"qo'shimcha qaytgan (nazoratdan ortiq): {_n(a.get('cost_per_extra_returned_uzs'))} so'm"
                     + (" (taxminiy, dry-run)" if s.get("dry_run") else ""))
    gl = (rep.get("results") or {}).get("global") or {}
    if gl.get("incremental_orders", {}).get("value") is not None:
        lines.append(f"Global 5% nazoratga nisbatan: {_n(gl['incremental_orders']['value'])} qaytgan, "
                     f"{_mln(gl['incremental_margin_uzs']['value'])} so'm (n={gl['targeted']} vs {gl['global_control']})")
    t = rep.get("truth")
    if t and t.get("true_inside_ci") is not None:
        lines.append(f"✅ Isbot (simulyator haqiqati): haqiqiy samara {_pp(t['true_uplift_pp'])}, o'lchangan "
                     f"{_pp(t['measured_uplift_pp'])} — haqiqat 95% oraliq ichida: {'ha' if t['true_inside_ci'] else 'yo‘q'}")
    return "\n".join(lines)


def send_telegram(msg: str) -> str:
    """Send to the owner's Telegram chat if a token and owner exist; otherwise print. Returns where it went."""
    token = env("TELEGRAM_BOT_TOKEN")
    chat = None
    try:
        from ..bot.main import owner_id

        chat = owner_id()
    except Exception:
        chat = None
    if token and chat:
        try:
            for i in range(0, len(msg), 3900):
                r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                               json={"chat_id": chat, "text": msg[i:i + 3900]}, timeout=10)
                r.raise_for_status()
            return "telegram"
        except Exception as e:  # never print the token
            print(f"(Telegram yuborilmadi: {type(e).__name__}; konsolga chiqarildi)")
    print(msg)
    return "console"
