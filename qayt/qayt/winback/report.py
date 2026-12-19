"""Step 5: the "Why guests left" report for managers (Telegram, console, dashboard).

Built from the latest funnel run plus every live insight (voice demo / real calls) that arrived since.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import httpx

from ..config import env
from . import problems, store
from .reasons import LABEL_EN, LABEL_UZ, REASONS

_order_cache: dict[tuple, tuple[dict, dict, dict]] = {}


def _order_data(guest_refs: list[str]) -> tuple[dict, dict, dict, str | None]:
    """(monthly values, last-3-order flags, chance rates, error) from DuckDB; cached per guest set (the page polls
    every 2 s)."""
    key = tuple(sorted(set(guest_refs)))
    if key in _order_cache:
        return (*_order_cache[key], None)
    try:
        v = problems.guest_values(list(key))
        f = problems.order_flags(list(key))
        c = problems.chance_rates()
    except Exception as e:  # noqa: BLE001  (DuckDB held elsewhere, or no orders: rank without so'm)
        return {}, {}, {}, type(e).__name__
    if len(_order_cache) > 16:
        _order_cache.clear()
    _order_cache[key] = (v, f, c)
    return v, f, c, None


def _n(x) -> str:
    return f"{int(x):,}".replace(",", " ") if x is not None else "—"


def _pp(x) -> str:
    return f"{x:+.1f}".replace(".", ",") + " pp" if x is not None else "—"


def _pct(x) -> str:
    return f"{100 * x:.1f}%".replace(".", ",") if x is not None else "—"


def build(run_id: str | None = None) -> dict:
    run = None
    if run_id is None:
        run = store.latest_run()
        run_id = run["run_id"] if run else None
    else:
        run = next((r for r in [store.latest_run()] if r and r["run_id"] == run_id), None)
    summary = run["summary"] if run else {}
    ins = store.insights(run_id, include_live=True)

    by_reason: dict[str, list[dict]] = defaultdict(list)
    for i in ins:
        by_reason[i["reason"] if i["reason"] in REASONS else "other"].append(i)
    total = len(ins)
    top = []
    for code, items in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
        # live quotes first (the demo), then the longest real quotes
        quotes = [i["quote"] for i in sorted(items, key=lambda i: (i["origin"] != "live", -len(i["quote"] or "")))
                  if i.get("quote")][:2]
        top.append({"reason": code, "label_uz": LABEL_UZ[code], "label_en": LABEL_EN[code], "count": len(items),
                    "share": round(len(items) / total, 3) if total else 0, "quotes": quotes,
                    "live": sum(i["origin"] == "live" for i in items)})

    def breakdown(key: str) -> list[dict]:
        acc: dict[str, Counter] = defaultdict(Counter)
        for i in ins:
            v = (i.get("details") or {}).get(key)
            if v:
                acc[v][i["reason"]] += 1
        rows = [{"name": k, "total": sum(c.values()),
                 "reasons": [{"reason": r, "label_uz": LABEL_UZ.get(r, r), "count": n} for r, n in c.most_common(3)]}
                for k, c in acc.items()]
        return sorted(rows, key=lambda r: -r["total"])

    callbacks = [{"guest_ref": i["guest_ref"], "reason": i["reason"], "label_uz": LABEL_UZ.get(i["reason"], i["reason"]),
                  "summary": i.get("summary"), "branch": (i.get("details") or {}).get("branch"),
                  "dish": (i.get("details") or {}).get("dish"), "origin": i["origin"], "received_at": i["received_at"]}
                 for i in ins if i.get("wants_callback")]
    callbacks.sort(key=lambda c: (c["origin"] != "live", c["received_at"]), reverse=False)
    live = [i for i in ins if i["origin"] == "live"]
    live.sort(key=lambda i: i["received_at"], reverse=True)

    w1 = (summary.get("wave1") or {}).get("results") or {}
    w2 = summary.get("wave2") or {}
    funnel = {
        "lapsed": (summary.get("lapsed") or {}).get("total"),
        "sms": (w1.get("all") or {}).get("treated"),
        "control": (w1.get("all") or {}).get("control"),
        "returned_rate": (w1.get("all") or {}).get("treated_rate"),
        "control_rate": (w1.get("all") or {}).get("control_rate"),
        "lift_pp": (w1.get("all") or {}).get("lift_pp"),
        "called": w2.get("called"), "answered": w2.get("answered"),
        "reasons": w2.get("interviewed"), "live_interviews": len(live),
    }
    n_lapsed = (summary.get("lapsed") or {}).get("total")
    values, flags, chance, order_error = _order_data([i["guest_ref"] for i in ins])
    ranking = problems.rank(ins, n_lapsed, values, flags, chance)
    ranking["order_data"] = "simulator" if summary.get("simulated") else "orders"
    ranking["order_error"] = order_error
    fixes = store.fixes()
    fixed = {}
    for fx in fixes:  # newest first
        fixed.setdefault(fx["reason"], {"fix_id": fx["fix_id"], "created_at": fx["created_at"], "note": fx.get("note")})
    for row in ranking["rows"] + ranking["context"]:
        row["fixed"] = fixed.get(row["reason"])
    return {"run_id": run_id, "summary": summary, "funnel": funnel, "top_reasons": top, "by_branch": breakdown("branch"),
            "by_dish": breakdown("dish"), "callbacks": callbacks, "live": live[:10], "insights_total": total,
            "proof": summary.get("proof"), "problems": ranking,
            "problems_by_branch": problems.breakdown(ins, "branch"), "problems_by_dish": problems.breakdown(ins, "dish"),
            "emerging": problems.emerging(ins), "fixes": fixes[:5]}


def text(rep: dict | None = None, max_callbacks: int = 12) -> str:
    rep = rep or build()
    s = rep["summary"]
    if not s and not rep["insights_total"]:
        return "Hali win-back natijasi yo'q: `uv run qayt winback` ni ishga tushiring."
    f = rep["funnel"]
    lines = []
    mode = "dry-run, simulyator" if s.get("simulated") else ("dry-run" if s.get("dry_run") else "jonli")
    lines.append(f"🔎 Nega mehmonlar ketdi? — {s.get('restaurant', '')} ({s.get('as_of', '')}, {mode})")
    lines.append("")
    lines.append("Voronka:")
    lines.append(f"  {_n(f['lapsed'])} uxlab qolgan (o'z ritmidan 3x+ kech) → {_n(f['sms'])} SMS + {_n(f['control'])} nazorat")
    lines.append(f"  → {s.get('params', {}).get('window_days', 7)} kunda qaytdi {_pct(f['returned_rate'])} "
                 f"(nazorat {_pct(f['control_rate'])}, {_pp(f['lift_pp'])})" if f["lift_pp"] is not None else "  → —")
    lines.append(f"  → {_n(f['called'])} qo'ng'iroq → {_n(f['answered'])} javob → {_n(f['reasons'])} sabab"
                 + (f" (+{f['live_interviews']} jonli)" if f["live_interviews"] else ""))
    res = (s.get("wave1") or {}).get("results") or {}
    if res.get("abrupt") and res.get("fading"):
        lines.append("")
        lines.append("Kupon segmentlar bo'yicha (o'lchangan, taxmin emas):")
        for seg, name in (("abrupt", "keskin to'xtagan"), ("fading", "asta so'ngan")):
            r = res[seg]
            lines.append(f"  {name}: {_pct(r['treated_rate'])} vs nazorat {_pct(r['control_rate'])} "
                         f"= {_pp(r['lift_pp'])} [90% CI {_pp(r['ci90_pp'][0])[:-3]}..{_pp(r['ci90_pp'][1])}], "
                         f"n={r['treated']}+{r['control']}")
        d = res.get("segment_difference")
        if d:
            verdict = "farq ishonchli" if d["significant"] else "farq hali ishonchsiz (ko'proq mehmon kerak)"
            lines.append(f"  farq (asta − keskin): {_pp(d['fading_minus_abrupt_pp'])} → {verdict}")
    a = res.get("all") or {}
    if a:
        lines.append(f"Qaytgan mehmon narxi: {_n(a.get('cost_per_returned_uzs'))} so'm; "
                     f"qo'shimcha qaytgan (nazoratdan ortiq): {_n(a.get('cost_per_extra_returned_uzs'))} so'm"
                     + (" (taxminiy, dry-run)" if s.get("dry_run") else ""))
    if rep["top_reasons"]:
        lines.append("")
        lines.append("Asosiy sabablar (intervyular):")
        for i, t in enumerate(rep["top_reasons"][:6], 1):
            q = f" — «{t['quotes'][0]}»" if t["quotes"] else ""
            lv = " 🔴jonli" if t["live"] else ""
            lines.append(f"  {i}. {t['label_uz']}: {t['count']} ({_pct(t['share'])}){lv}{q}")
    pr = rep.get("problems") or {}
    if pr.get("rows"):
        lines.append("")
        lines.append("🛠 Hal qilish kerak (so'm/oy xavf ostida, barcha uxlab qolganlarga proyeksiya):")
        for row in pr["rows"][:3]:
            lo, hi = row["som_month_ci90"]
            conf = (f", buyurtmalar tasdiqladi {row['confirmed']}/{row['checkable']}"
                    + (f" (tasodifan ~{_pct(row['chance_rate'])})" if row.get("chance_rate") is not None else "")
                    if row.get("checkable") else "")
            fx = " ✅hal qilindi" if row.get("fixed") else ""
            lines.append(f"  {row['rank']}. {row['label_uz']}: {row['count']} mehmon, ~{_n(row['som_month'])} so'm/oy "
                         f"[{_n(lo)}..{_n(hi)}], #1 bo'lish ehtimoli {_pct(row['p_first'])}{conf}{fx}")
        if pr.get("agreement") is not None:
            lines.append(f"  AI va kalit so'z ekstraktori mos: {_pct(pr['agreement'])} ({pr['agreement_n']} ta)")
    em = rep.get("emerging") or {}
    for a in em.get("alerts", [])[:2]:
        lines.append(f"⚠️ Yangi muammo o'smoqda: {a['label_uz']} — oxirgi 7 kunda {a['recent']}, "
                     f"oldingi 28 kunda {a['base']} (p={a['p_value']:.3f})".replace(".", ","))
    for fx in (rep.get("fixes") or [])[:1]:
        res = fx.get("results") or {}
        ab = res.get("A_minus_B")
        if ab:
            lo, hi = (f"{x:+.1f}".replace(".", ",") for x in ab["ci90_pp"])
            lines.append(f"🔁 «Hal qildik» testi ({fx['label_uz']}): A−B {_pp(ab['pp'])} "
                         f"[{lo}..{hi}] — oraliq, g'alaba emas"
                         + (" (simulyator)" if res.get("simulated") else ""))
    if rep["by_branch"]:
        lines.append("")
        lines.append("Filiallar: " + "; ".join(
            f"{b['name']}: " + ", ".join(f"{r['label_uz'].lower()} {r['count']}" for r in b["reasons"][:2])
            for b in rep["by_branch"][:4]))
    if rep["by_dish"]:
        lines.append("Taomlar: " + "; ".join(
            f"{b['name']}: " + ", ".join(f"{r['label_uz'].lower()} {r['count']}" for r in b["reasons"][:2])
            for b in rep["by_dish"][:4]))
    if rep["callbacks"]:
        lines.append("")
        lines.append(f"📞 Menejer bog'lansin ({len(rep['callbacks'])}) — Delever'da guest_ref bo'yicha toping:")
        for c in rep["callbacks"][:max_callbacks]:
            where = ", ".join(x for x in (c.get("branch"), c.get("dish")) if x)
            lines.append(f"  • {c['guest_ref']} — {c['label_uz'].lower()}" + (f" ({where})" if where else "")
                         + (" 🔴jonli" if c["origin"] == "live" else ""))
        if len(rep["callbacks"]) > max_callbacks:
            lines.append(f"  … yana {len(rep['callbacks']) - max_callbacks} ta (dashboard: /winback)")
    p = rep.get("proof")
    if p:
        lines.append("")
        lines.append(f"✅ Isbot (simulyator haqiqati): sabablar aralashmasi {_pct(p['mix_overlap'])} mos, "
                     f"har bir qo'ng'iroq {_pct(p['per_call_accuracy'])} to'g'ri ({p['interviews']} intervyu)")
    w2 = s.get("wave2") or {}
    if w2.get("opt_outs"):
        lines.append(f"🚫 {w2['opt_outs']} mehmon qo'ng'iroqdan voz kechdi — darhol bajarildi.")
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
