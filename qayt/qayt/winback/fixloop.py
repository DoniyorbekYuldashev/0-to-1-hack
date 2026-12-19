"""Step 7: close the loop. The manager marks a problem fixed -> the guests who named it hear "we fixed it" -> measure.

Guests whose interview reason is the problem (SMS consent, not opted out) are split deterministically by guest_ref:
  A (40%) "we fixed it" + the manager's one line + an offer,
  B (40%) the same offer only,
  C (20%) holdout, nothing sent.
The SMS text comes from a template: the problem's name, the manager's line (scrubbed, shown before sending) and the
discount. Nothing else is said. Sent through the SMS service, dry-run by default, inside 09:00-18:00 on the
(simulated) clock. The simulator then draws the 14-day return from each guest's hidden reason (an ASSUMPTION, see
simtruth.FIX_TELL_LIFT); on real data the return would be matched from orders by promo code (not built yet).

Honest about size: about 685 guests per arm are needed to detect 10% -> 15% (alpha 0.05, power 80%), so a pilot
gives an interval, not a win.
"""
from __future__ import annotations

import hashlib
import math
import re
import uuid
from datetime import datetime, time, timedelta

from ..analytics.planner import _code
from ..config import TZ
from ..outreach.messages import render
from . import simtruth, store
from .problems import wilson
from .reasons import LABEL_RU, LABEL_UZ, LABEL_UZ_CYRL, REASONS

ARMS = (("A", 0.40), ("B", 0.40), ("C", 0.20))
NOTE_MAX = 100
WINDOW_DAYS = 14
SMALL_ARM = 100        # below this per arm, any "difference" is shown as a pilot interval, never as a result
OPEN, CLOSE = time(9, 0), time(18, 0)
HONEST = ("~685 guests per arm are needed to detect 10% -> 15%; this is an interval, not a win")
HONEST_UZ = "10% → 15% farqni ko'rish uchun har guruhda ~685 mehmon kerak: bu natija oraliq, g'alaba emas."

TEMPLATES = {
    "uz_latn": "Salom! {brand}: siz aytgan muammo ({problem}) bo'yicha chora ko'rdik: {note}. "
               "Qaytib ko'ring: -{d}%, kod {code}, {until} gacha.",
    "uz_cyrl": "Салом! {brand}: сиз айтган муаммо ({problem}) бўйича чора кўрдик: {note}. "
               "Қайтиб кўринг: -{d}%, код {code}, {until} гача.",
    "ru": "Здравствуйте! {brand}: мы исправили проблему, о которой вы рассказали ({problem}): {note}. "
          "Попробуйте снова: -{d}% по коду {code}, до {until}.",
}


def _u(key: str) -> float:
    return int(hashlib.sha256(key.encode()).hexdigest()[:13], 16) / 16 ** 13


def arm_for(reason: str, guest_ref: str) -> str:
    """Deterministic A/B/C split by problem and guest (the same guest always lands in the same arm)."""
    u, acc = _u(f"fixarm:{reason}:{guest_ref}"), 0.0
    for arm, share in ARMS:
        acc += share
        if u < acc:
            return arm
    return ARMS[-1][0]


def next_slot(dt: datetime) -> datetime:
    """The first moment at or after dt inside 09:00-18:00 Tashkent (sends at 09:30 when moved)."""
    dt = dt.astimezone(TZ)
    if OPEN <= dt.time() < CLOSE:
        return dt
    day = dt.date() if dt.time() < OPEN else dt.date() + timedelta(days=1)
    return datetime.combine(day, time(9, 30), tzinfo=TZ)


def _drop_phone_like(text: str) -> str:
    """Remove (not mask) anything with 7+ digits or a masked number: an SMS to guests never carries a phone number."""
    def cut(m: re.Match) -> str:
        g = m.group()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", g.strip()):
            return g
        return "" if (len(re.sub(r"\D", "", g)) >= 7 or "*" in g) else g

    return re.sub(r"\+?\d[\d\s\-()*]{5,}\d", cut, text)


def clean_note(note: str) -> str:
    note = " ".join(str(note or "").split())
    note = " ".join(_drop_phone_like(store.scrub(note)).split())
    return note[:NOTE_MAX].rstrip(" .,;:")


def problem_label(reason: str, language: str) -> str:
    if language == "ru":
        return LABEL_RU[reason]
    if language == "uz_cyrl":
        return LABEL_UZ_CYRL[reason].lower()
    return LABEL_UZ[reason].lower()


def message(arm: str, language: str, *, brand: str, reason: str, note: str, d: int, code: str, until: str,
            dish: str | None) -> str | None:
    if arm == "C":
        return None
    if arm == "A":
        t = TEMPLATES.get(language) or TEMPLATES["uz_latn"]
        return t.format(brand=brand, problem=problem_label(reason, language), note=note, d=d, code=code, until=until)
    return render("winback", language, brand=brand, dish=dish or "Osh", d=d, code=code, until=until)


def _rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"n": n, "returned": k, "rate": round(k / n, 4) if n else None, "ci90": [round(lo, 4), round(hi, 4)]}


def _diff(a: dict, b: dict) -> dict | None:
    """Difference of two rates with Newcombe's hybrid score interval (90%): stays inside [-100, 100] pp and behaves
    with the small arms a pilot has."""
    if not a["n"] or not b["n"]:
        return None
    pa, pb = a["returned"] / a["n"], b["returned"] / b["n"]
    (la, ua), (lb, ub) = wilson(a["returned"], a["n"]), wilson(b["returned"], b["n"])
    d = pa - pb
    lo = d - math.sqrt((pa - la) ** 2 + (ub - pb) ** 2)
    hi = d + math.sqrt((ua - pa) ** 2 + (pb - lb) ** 2)
    return {"pp": round(100 * d, 1), "ci90_pp": [round(100 * lo, 1), round(100 * hi, 1)],
            "significant": bool(lo > 0 or hi < 0), "small_sample": min(a["n"], b["n"]) < SMALL_ARM}


def _guests_with(reason: str, run_id: str | None) -> list[dict]:
    seen: dict[str, dict] = {}
    for i in store.insights(run_id, include_live=True):
        if i.get("reason") == reason and i.get("source") != "sim_spike":
            seen[i["guest_ref"]] = i
    return list(seen.values())


def _profiles(guest_refs: list[str]) -> dict[str, dict]:
    """Consent, opt-out, language and favourite dish from Qayt's guest table (DuckDB). Never a phone number."""
    if not guest_refs:
        return {}
    from .. import db

    d = db.df("""SELECT guest_ref, language, consent_sms, opted_out_sms FROM guests
                 WHERE list_contains(?, guest_ref)""", [list(guest_refs)])
    return {r.guest_ref: {"language": r.language or "uz_latn", "consent_sms": bool(r.consent_sms),
                          "opted_out_sms": bool(r.opted_out_sms)} for r in d.itertuples()}


def mark_fixed(reason: str, note: str, *, discount_pct: int = 15, send: bool = False, channels: dict | None = None,
               use_services: bool = True, dry_run: bool = True, now: datetime | None = None,
               profiles: dict[str, dict] | None = None, brand: str | None = None,
               restaurant_id: str | None = None) -> dict:
    """Preview (send=False) or send (send=True, dry-run by default) the "we fixed it" test for one problem."""
    if reason not in REASONS:
        raise ValueError(f"unknown reason {reason!r}")
    note = clean_note(note)
    if not note:
        raise ValueError("a one-line note on what was fixed is required")
    discount_pct = int(max(5, min(30, discount_pct)))
    run = store.latest_run()
    run_id = run["run_id"] if run else None
    summary = (run or {}).get("summary") or {}
    brand = brand or summary.get("restaurant")
    restaurant_id = restaurant_id or summary.get("restaurant_id")
    if brand is None or restaurant_id is None:
        from .. import db

        rest = db.df("SELECT restaurant_id, name FROM restaurants LIMIT 1").iloc[0].to_dict()
        brand = brand or str(rest.get("name", "Restoran")).replace(" (demo)", "")
        restaurant_id = restaurant_id or rest["restaurant_id"]

    # the clock: in a simulated dry run, the day after the interview calls; otherwise now
    calls_at = (summary.get("sim_clock") or {}).get("calls_at")
    if now is None:
        now = (datetime.fromisoformat(calls_at) + timedelta(days=1)).replace(hour=11, minute=0) \
            if (calls_at and dry_run and summary.get("simulated")) else datetime.now(TZ)
    send_at = next_slot(now)
    fix_id = f"fix-{send_at:%Y%m%d}-{reason}"
    until = (send_at + timedelta(days=WINDOW_DAYS - 1)).strftime("%d.%m")
    valid_to = (send_at + timedelta(days=WINDOW_DAYS)).replace(hour=23, minute=0)

    guests = _guests_with(reason, run_id)
    profiles = profiles if profiles is not None else _profiles([g["guest_ref"] for g in guests])
    truth = {g["guest_ref"]: g for g in store.run_guests(run_id)} if run_id else {}
    rows, excluded = [], {"no_sms_consent_or_opted_out": 0, "unknown_guest": 0}
    for g in sorted(guests, key=lambda x: x["guest_ref"]):
        p = profiles.get(g["guest_ref"])
        if p is None:
            excluded["unknown_guest"] += 1
            continue
        if not p["consent_sms"] or p["opted_out_sms"]:
            excluded["no_sms_consent_or_opted_out"] += 1
            continue
        arm = arm_for(reason, g["guest_ref"])
        code = _code(fix_id, g["guest_ref"]) if arm != "C" else None
        dish = (truth.get(g["guest_ref"]) or {}).get("fav_dish") or (g.get("details") or {}).get("dish")
        rows.append({"guest_ref": g["guest_ref"], "arm": arm, "language": p["language"], "promo_code": code,
                     "text": message(arm, p["language"], brand=brand, reason=reason, note=note, d=discount_pct,
                                     code=code or "", until=until, dish=dish)})
    arms = {a: sum(r["arm"] == a for r in rows) for a, _ in ARMS}
    samples = {}
    for lang in ("uz_latn", "uz_cyrl", "ru"):
        samples[lang] = {a: message(a, lang, brand=brand, reason=reason, note=note, d=discount_pct, code="XXXXXX",
                                    until=until, dish="Osh") for a in ("A", "B")}
    out = {"fix_id": fix_id, "reason": reason, "label_uz": LABEL_UZ[reason], "note": note,
           "discount_pct": discount_pct, "send_at": send_at.isoformat(), "dry_run": dry_run, "run_id": run_id,
           "guests": len(rows), "arms": arms, "excluded": excluded, "samples": samples, "honest": HONEST_UZ,
           "sent": False}
    if not send:
        return out

    from .channels import get_channels

    sms = (channels or get_channels(use_services))["sms"]
    statuses: dict[str, int] = {}
    for r in rows:
        if r["arm"] == "C":
            r["status"] = "holdout"
            continue
        req = {"request_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"qayt:{fix_id}:{r['guest_ref']}")),
               "restaurant_id": restaurant_id, "restaurant_name": brand, "campaign_id": fix_id, "purpose": "offer",
               "variant": r["arm"], "guest_ref": r["guest_ref"], "channel": "sms", "language": r["language"],
               "message": r["text"],
               "offer": {"promo_code": r["promo_code"], "discount_pct": discount_pct, "dish": None,
                         "valid_from": send_at.isoformat(), "valid_to": valid_to.isoformat()},
               "send_at": send_at.isoformat(), "consent": {"sms": True, "call": False}, "dry_run": dry_run}
        if dry_run:
            req["simulate"] = {"now": send_at.isoformat()}
        res = sms.send(req)
        r["status"] = res.get("status")
        r["status_reason"] = res.get("reason")
        statuses[str(res.get("status"))] = statuses.get(str(res.get("status")), 0) + 1

    # 14-day return: simulator only (hidden truth); real data needs promo-code matching from orders (not built)
    results = None
    simulated = bool(truth) and any("true_reason" in t for t in truth.values())
    if simulated:
        delivered = {"sent", "delivered", "queued", "holdout"}
        for r in rows:
            t = truth.get(r["guest_ref"])
            if not t or "true_reason" not in t:
                r["returned"] = None
                continue
            got = r["status"] in delivered
            p = simtruth.p_return_fix(t["true_reason"], reason, r["arm"] if got else "C", discount_pct,
                                      float(t.get("price_sensitivity", 0.45)), float(t.get("p0_true", 0.02)))
            r["returned"] = simtruth.returned_after_fix(fix_id, r["guest_ref"], p)
        per = {a: _rate(sum(bool(r.get("returned")) for r in rows if r["arm"] == a),
                        sum(r.get("returned") is not None for r in rows if r["arm"] == a)) for a, _ in ARMS}
        results = {"window_days": WINDOW_DAYS, "per_arm": per, "A_minus_B": _diff(per["A"], per["B"]),
                   "A_minus_C": _diff(per["A"], per["C"]), "simulated": True,
                   "assumption": "simulator: fix-and-tell lift only when the fix matches the true reason "
                                 "(simtruth.FIX_TELL_LIFT)"}
    out |= {"sent": True, "statuses": statuses, "results": results,
            "rows": [{k: v for k, v in r.items() if k != "text"} for r in rows]}
    store.save_fix(fix_id, reason, {k: v for k, v in out.items() if k != "rows"} | {"n_rows": len(rows)})
    return out


def _pc(x) -> str:
    return "—" if x is None else f"{100 * x:.1f}%".replace(".", ",")


def text(out: dict) -> str:
    """Short Uzbek summary of a preview or a sent fix test (CLI and Telegram)."""
    a = out["arms"]
    lines = [f"🔁 «Hal qilindi»: {out['label_uz']} — «{out['note']}»",
             (f"  {out['guests']} mehmon (shu sababni aytgan, SMS roziligi bor): A {a['A']} «hal qildik»+chegirma, "
              f"B {a['B']} faqat chegirma, C {a['C']} hech narsa (nazorat)"),
             f"  Yuborish vaqti: {out['send_at'][:16].replace('T', ' ')} (09:00–18:00 ichida)"
             + (", dry-run" if out.get("dry_run") else ""),
             f"  A matni: {out['samples']['uz_latn']['A']}"]
    res = out.get("results")
    if res:
        per = res["per_arm"]
        lines.append("  14 kunda qaytdi" + (" (simulyator)" if res.get("simulated") else "") + ": " + "; ".join(
            f"{k} {_pc(v['rate'])} [{_pc(v['ci90'][0])}..{_pc(v['ci90'][1])}] n={v['n']}" for k, v in per.items()))
        for key, name in (("A_minus_B", "A−B («hal qildik» so'zining o'zi)"), ("A_minus_C", "A−C (jami effekt)")):
            d = res.get(key)
            if d:
                lo, hi = (f"{x:+.1f}".replace(".", ",") for x in d["ci90_pp"])
                verdict = (" — kichik namuna, xulosa qilmang" if d.get("small_sample")
                           else "" if d["significant"] else " — ishonchsiz")
                lines.append(f"  {name}: {d['pp']:+.1f} pp".replace(".", ",") + f" [{lo}..{hi}]{verdict}")
    elif not out.get("sent"):
        lines.append("  (ko'rib chiqish: hali hech narsa yuborilmadi)")
    lines.append("  " + out["honest"])
    return "\n".join(lines)
