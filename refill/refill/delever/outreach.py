"""From a plan to messages, and from the next sync to the measured result.

For every guest who gets an offer: a personal promo code, the text in Uzbek and Russian, when to send it, and how
long it is valid. Refill never sends and never writes to Delever: it produces a send list (dry-run). The restaurant
creates the codes in Delever and sends through its own bot or app, only to guests who agreed to receive offers, and
only 09:00-18:00 Tashkent (PP-265). Measurement needs no codes: after the next sync, guests who got the offer are
compared with the local control by whether they ordered and what the restaurant kept after food cost and discounts.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from datetime import datetime, timedelta

import pandas as pd

from ..config import VAR_DIR
from . import patterns as P
from .routines import OCCASION

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I
VALID_DAYS = 7
SEND_HOURS = (9, 18)                            # advertising messages only 09:00-18:00 (PP-265)
PLANS = "delever_plans"


def code_for(plan_id: str, guest_ref: str) -> str:
    h = hashlib.sha256(f"{plan_id}:{guest_ref}".encode()).digest()
    return "RF" + "".join(ALPHABET[b % 32] for b in h[:6])


def send_at(row: dict, now: datetime) -> datetime:
    """Next allowed moment: an hour before the guest's habit (lunch -> 10:00), inside 09:00-18:00."""
    occ = OCCASION.get(row.get("routine_place") or "") if row.get("routine_kind") == "occasion" else None
    fav = row.get("fav_hour")
    hour = occ["send_hour"] if occ else (int(fav) - 1 if fav is not None and fav == fav else 11)
    hour = min(max(hour, SEND_HOURS[0]), SEND_HOURS[1] - 1)
    t = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    if occ and occ["days"] == "Mon-Fri":
        while t.weekday() >= 5:
            t += timedelta(days=1)
    if occ and occ["days"] == "Sat-Sun":
        while t.weekday() < 5:
            t += timedelta(days=1)
    return t


def valid_hours(row: dict) -> str | None:
    if row.get("routine_kind") == "occasion" and row.get("routine_place") in OCCASION:
        o = OCCASION[row["routine_place"]]
        return f"{o['days']} {o['hours'][0]:02d}:00-{o['hours'][1]:02d}:00"
    if row.get("window"):
        return f"every day {row['window']}h"
    return None


def message(row: dict, restaurant: str, code: str | None, until: str) -> dict:
    """Short text in Uzbek (Latin) and Russian. No names: Refill does not know them."""
    rest = (restaurant or "").replace(" (fixture)", "") or "Restoran"
    prod = row.get("product") or "sevimli taomingiz"
    pct = int(round((row.get("level") or 0) * 100))
    stop_uz = "Rad etish: /stop" if row.get("reach") == "telegram" else "Rad etish: STOP"
    stop_ru = "Отписаться: /stop" if row.get("reach") == "telegram" else "Отписаться: STOP"
    kind = row.get("routine_kind") if row.get("goal") == "routine" else None
    occ = OCCASION.get(row.get("routine_place") or "") if kind == "occasion" else None
    if pct == 0:
        if occ:
            return {"uz": f"{rest}: {occ['uz']} {prod}? Buyurtma botimizda yoki ilovada. {stop_uz}",
                    "ru": f"{rest}: {prod} {occ['ru']}? Закажите в нашем боте или приложении. {stop_ru}"}
        return {"uz": f"{rest}: {prod} sizni kutmoqda. Buyurtma botimizda yoki ilovada. {stop_uz}",
                "ru": f"{rest}: {prod} ждёт вас. Закажите в нашем боте или приложении. {stop_ru}"}
    tail_uz, tail_ru = f"Promokod: {code}, {until} gacha. {stop_uz}", f"Промокод: {code}, до {until}. {stop_ru}"
    if occ:
        return {"uz": f"{rest}: {occ['uz']} {prod} -{pct}%, faqat siz uchun. {tail_uz}",
                "ru": f"{rest}: {prod} −{pct}% {occ['ru']}, только для вас. {tail_ru}"}
    if kind == "dish":
        return {"uz": f"{rest}: keyingi buyurtmangizga {prod} qo'shing, -{pct}%. {tail_uz}",
                "ru": f"{rest}: добавьте {prod} к следующему заказу со скидкой {pct}%. {tail_ru}"}
    if kind == "channel" or row.get("goal") == "direct":
        return {"uz": f"{rest}: botimiz yoki ilovamiz orqali buyurtma bering, {prod} -{pct}%. {tail_uz}",
                "ru": f"{rest}: закажите в нашем боте или приложении, {prod} −{pct}%. {tail_ru}"}
    if row.get("goal") == "quiet_hours" and row.get("window"):
        return {"uz": f"{rest}: soat {row['window']} oralig'ida {prod} -{pct}%. {tail_uz}",
                "ru": f"{rest}: {prod} −{pct}% с {row['window']} ч. {tail_ru}"}
    return {"uz": f"{rest}: sizni sog'indik! {prod} -{pct}%, faqat siz uchun. {tail_uz}",
            "ru": f"{rest}: мы скучаем! {prod} −{pct}%, только для вас. {tail_ru}"}


def offer_label(row: dict) -> str:
    pct = int(round((row.get("level") or 0) * 100))
    what = f"-{pct}% on {row.get('product')}" if pct else f"reminder: {row.get('product')}"
    return what + (f" ({valid_hours(row)})" if valid_hours(row) else "")


def decorate(rows: list[dict], plan_id: str, restaurant: str, now: datetime) -> list[dict]:
    """Add code, send time, validity and message text to plan rows (treated guests)."""
    out = []
    for r in rows:
        when = send_at(r, now)
        until = (when + timedelta(days=VALID_DAYS)).strftime("%d.%m")
        code = code_for(plan_id, r["guest_ref"]) if (r.get("level") or 0) > 0 else None
        m = message(r, restaurant, code, until)
        out.append({**r, "code": code, "send_at": when.strftime("%Y-%m-%d %H:%M"), "valid_until": until,
                    "valid_hours": valid_hours(r), "offer": offer_label(r), "text_uz": m["uz"], "text_ru": m["ru"]})
    return out


# ---------------------------------------------------------------- saved plans

def _plan_file(plan_id: str):
    if not plan_id or "/" in plan_id or "\\" in plan_id or ".." in plan_id:
        raise ValueError("bad plan id")
    return VAR_DIR / PLANS / f"{plan_id}.json"


def load_plan(plan_id: str) -> dict:
    f = _plan_file(plan_id)
    if not f.exists():
        raise FileNotFoundError(f"no saved plan {plan_id}")
    return json.loads(f.read_text(encoding="utf-8"))


def plans(limit: int = 20) -> list[dict]:
    pdir = VAR_DIR / PLANS
    if not pdir.exists():
        return []
    out = []
    for f in sorted(pdir.glob("dlv_*.json"), key=lambda f: f.stat().st_mtime, reverse=True)[:limit]:
        p = json.loads(f.read_text(encoding="utf-8"))
        out.append({k: p.get(k) for k in ("plan_id", "created_at", "goal", "budget", "treated", "local_control", "kind")})
    return out


APPROVALS = "delever_approvals.json"


def approvals() -> dict:
    """Plans the manager approved: {plan_id: {"approved_at", "dry_run"}}. Only these count as contacted."""
    f = VAR_DIR / APPROVALS
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def approve(plan_id: str, dry_run: bool = True) -> dict:
    load_plan(plan_id)   # raises for an unknown plan
    a = approvals()
    a.setdefault(plan_id, {"approved_at": datetime.now().isoformat(timespec="seconds"), "dry_run": dry_run})
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    tmp = VAR_DIR / (APPROVALS + ".tmp")
    tmp.write_text(json.dumps(a, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(VAR_DIR / APPROVALS)
    return a[plan_id]


SEND_COLUMNS = ["guest_ref", "reach", "send_at", "code", "offer", "valid_until", "valid_hours", "text_uz", "text_ru"]


def send_list(plan_id: str) -> list[dict]:
    """Every treated guest of a saved plan with code, time and text. Control guests are not on it."""
    p = load_plan(plan_id)
    if p.get("kind") == "scenarios":
        from .scenarios import send_list as scenario_send_list

        return scenario_send_list(p)
    rows = [r for r in p.get("assignments", []) if not r.get("control")]
    now = datetime.fromisoformat(p["created_at"]) if p.get("created_at") else datetime.now()
    return decorate(rows, p["plan_id"], p.get("restaurant") or "", now)


def send_list_csv(plan_id: str) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=SEND_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for r in send_list(plan_id):
        w.writerow(r)
    return buf.getvalue()


# ---------------------------------------------------------------- measured result

def measure(plan_id: str, d: dict | None = None, horizon_days: int = VALID_DAYS) -> dict:
    """Treated vs local control after the offers went out: who ordered, extra orders, money kept. Needs a new sync."""
    p = load_plan(plan_id)
    d = d or P.load()
    if p.get("kind") == "scenarios":
        from .scenarios import measure as scenario_measure

        return scenario_measure(p, d, horizon_days)
    start = pd.Timestamp(p["created_at"])
    end = start + pd.Timedelta(days=horizon_days)
    asof = pd.Timestamp(d["asof"])
    days_after = max(0.0, (min(asof, end) - start).total_seconds() / 86400)
    a = pd.DataFrame(p.get("assignments", []))
    if a.empty:
        return {"plan_id": plan_id, "status": "empty"}
    base = {"plan_id": plan_id, "sent": p.get("created_at"), "days_of_data_after": round(days_after, 1),
            "horizon_days": horizon_days, "treated": int((~a["control"]).sum()), "control": int(a["control"].sum())}
    if days_after < 1:
        return {**base, "status": "waiting",
                "note": "no orders after the plan yet: send the offers, then run `refill delever-sync` again"}
    o = P._done(d["orders"])
    o = o[(o["created_at"] > start) & (o["created_at"] <= end) & o["guest_ref"].isin(set(a["guest_ref"]))].copy()
    fc = float(d["meta"].get("food_cost_ratio") or 0.35)
    o["kept"] = o["total_uzs"] - fc * o["subtotal_uzs"].where(o["subtotal_uzs"] > 0, o["total_uzs"])
    per = o.groupby("guest_ref").agg(orders=("order_id", "size"), kept=("kept", "sum"), discount=("discount_uzs", "sum"))
    a = a.join(per, on="guest_ref").fillna({"orders": 0, "kept": 0, "discount": 0})
    a["ordered"] = a["orders"] > 0
    g = a.groupby("control").agg(n=("guest_ref", "size"), ordered=("ordered", "mean"), orders=("orders", "mean"),
                                 kept=("kept", "mean"), discount=("discount", "mean"))
    if not {True, False} <= set(g.index):
        return {**base, "status": "no_control"}
    t, c = g.loc[False], g.loc[True]
    diff = float(t["ordered"] - c["ordered"])
    se = math.sqrt(t["ordered"] * (1 - t["ordered"]) / t["n"] + c["ordered"] * (1 - c["ordered"]) / c["n"])
    n_t = int(t["n"])
    return {**base, "status": "measured" if days_after >= horizon_days else "partial",
            "ordered_treated": round(float(t["ordered"]), 3), "ordered_control": round(float(c["ordered"]), 3),
            "lift_pp": round(diff * 100, 1), "lift_ci95_pp": [round((diff - 1.96 * se) * 100, 1), round((diff + 1.96 * se) * 100, 1)],
            "extra_orders": round(float(t["orders"] - c["orders"]) * n_t, 1),
            "net_kept_uzs": round(float(t["kept"] - c["kept"]) * n_t, -3),
            "discount_given_uzs": round(float(t["discount"]) * n_t, -3),
            "proven": bool(diff - 1.96 * se > 0),
            "note": "money kept = order total after discounts minus food cost; treated minus control, per treated guest"}
