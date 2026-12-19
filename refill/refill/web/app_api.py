"""JSON API of the manager's app at /app/ (contract: docs/web-app-api.md).

Everything reads the anonymized Delever tables (real or the simulated network). Nothing here sends a message:
approving a campaign marks it approved and prepares the send list (dry run).
"""
from __future__ import annotations

import asyncio
import json
import math
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..config import VAR_DIR, Guardrails, env

router = APIRouter(prefix="/api/app")

SETTINGS_FILE = "app_settings.json"
PILOTS_FILE = "pilot_requests.jsonl"
EDITABLE = {"budget_month_uzs": int, "max_discount": float, "margin_floor": float, "freq_cap_days": int,
            "control_share": float, "channels": dict}
LIMITS = {"budget_month_uzs": (0, 1_000_000_000), "max_discount": (0.0, 0.5), "margin_floor": (0.0, 0.9),
          "freq_cap_days": (1, 60), "control_share": (0.02, 0.5)}
_lock = threading.Lock()


class Limiter:
    """In-memory limits for the costly endpoints on a public link: per client per hour, and for everyone per day."""

    def __init__(self, per_hour: int, per_day: int):
        self.per_hour, self.per_day = per_hour, per_day
        self.hits: dict[str, list[float]] = {}
        self.day: list[float] = []

    def allow(self, who: str) -> bool:
        import time

        now = time.time()
        with _lock:
            h = [t for t in self.hits.get(who, []) if now - t < 3600]
            self.day = [t for t in self.day if now - t < 86400]
            if len(h) >= self.per_hour or len(self.day) >= self.per_day:
                self.hits[who] = h
                return False
            h.append(now)
            self.hits[who] = h
            self.day.append(now)
            if len(self.hits) > 5000:   # forget idle clients
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < 3600}
            return True


CHAT_LIMIT = Limiter(int(env("REFILL_CHAT_PER_HOUR", "20")), int(env("REFILL_CHAT_PER_DAY", "400")))
PLAN_LIMIT = Limiter(int(env("REFILL_PLAN_PER_HOUR", "30")), int(env("REFILL_PLAN_PER_DAY", "500")))
LIMIT_TEXT = {"uz": "Juda ko'p so'rov. Birozdan keyin qayta urinib ko'ring.",
              "ru": "Слишком много запросов. Попробуйте чуть позже.",
              "en": "Too many requests. Please try again a little later."}


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


# ------------------------------------------------------------------------------------------------ helpers

def _clean(v: Any) -> Any:
    """JSON-safe: NaN/inf -> None, numpy and dates -> plain values."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_clean(x) for x in v]
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if hasattr(v, "item") and not isinstance(v, (int, float)):   # numpy scalar
        try:
            v = v.item()
        except (ValueError, TypeError):
            return str(v)
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, int):
        return v
    return str(v)


async def _run(fn, *a, **kw):
    return await asyncio.to_thread(fn, *a, **kw)


def _ok(obj: Any) -> JSONResponse:
    return JSONResponse(_clean(obj))


def _read_json(name: str, default: Any) -> Any:
    f = VAR_DIR / name
    if not f.exists():
        return default
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(name: str, obj: Any) -> None:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    tmp = VAR_DIR / (name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(VAR_DIR / name)


def _approvals() -> dict:
    from ..delever import outreach as O

    return O.approvals()


def _synced() -> dict:
    from ..delever import patterns as P

    return P.status()


def _summary() -> dict:
    from ..delever import scenarios as S

    if not _synced().get("synced"):
        return {"network": False}
    return S.summary_cached()


def _week_plan() -> str | None:
    from ..delever import patterns as P

    try:
        return P.load()["meta"].get("week_after_plan")
    except Exception:
        return None


# ------------------------------------------------------------------------------------------------ settings

def settings() -> dict:
    g = Guardrails()
    s = {"budget_month_uzs": 10_000_000, "max_discount": round(g.max_discount_pct / 100, 2),
         "margin_floor": float(env("REFILL_MARGIN_FLOOR", "0.30")), "freq_cap_days": 7,
         "send_window": [9, 18], "control_share": 0.05, "channels": {"telegram": True, "sms": False}}
    s.update({k: v for k, v in _read_json(SETTINGS_FILE, {}).items() if k in EDITABLE})
    s["delever"] = {"connected": bool(_synced().get("synced")) and not _synced().get("simulated"),
                    "how": "Pilot: we connect your restaurant with Delever for you"}
    s["payments"] = {"click": "coming soon"}
    s["dry_run"] = g.dry_run
    return s


def update_settings(body: dict) -> dict:
    cur = _read_json(SETTINGS_FILE, {})
    for k, typ in EDITABLE.items():
        if k not in body or body[k] is None:
            continue
        v = body[k]
        if typ is dict:
            if isinstance(v, dict):
                cur[k] = {str(a): bool(b) for a, b in v.items() if a in ("telegram", "sms")}
            continue
        try:
            v = typ(v)
        except (TypeError, ValueError):
            continue
        lo, hi = LIMITS[k]
        cur[k] = min(max(v, lo), hi)
    with _lock:
        _write_json(SETTINGS_FILE, cur)
    return settings()


# ------------------------------------------------------------------------------------------------ me / today

def me() -> dict:
    from ..agent.harness import credentials_status
    from ..delever import patterns as P

    st = _synced()
    ai, _ = credentials_status()
    out = {"restaurant": st.get("restaurant"), "simulated": bool(st.get("simulated")), "network": bool(st.get("network")),
           "synced": bool(st.get("synced")), "ai_ready": ai, "delever_connected": bool(st.get("synced")) and not st.get("simulated"),
           "dry_run": Guardrails().dry_run, "currency": "UZS", "branches": st.get("branches_active")}
    if st.get("synced"):
        d = P.load()
        asof = d.get("asof")
        days = int(d["meta"].get("days") or 90)
        out["as_of"] = str(asof)
        try:
            end = datetime.fromisoformat(str(asof)).date()
            out["period"] = {"from": str(end - timedelta(days=days)), "to": str(end)}
        except ValueError:
            pass
    return out


BRIEF = {
    "uz": "**{rest}**: {guests} ta doimiy mehmon jim bo'lib qoldi, oyiga **{stake}** so'm xavf ostida. "
          "Eng katta sabab: **{top}** ({top_guests} mehmon, oyiga {top_money}). {held} talaba ta'tilda: ularga hozir hech narsa "
          "yubormaymiz.\n\nTavsiya: \"{top}\" uchun kampaniya rejalang, nazorat guruhi bilan.",
    "ru": "**{rest}**: {guests} постоянных гостей замолчали, под риском **{stake}** сум в месяц. "
          "Главная причина: **{top}** ({top_guests} гостей, {top_money} в месяц). {held} студентов на каникулах: им сейчас "
          "ничего не отправляем.\n\nСовет: запланируйте кампанию «{top}» с контрольной группой.",
    "en": "**{rest}**: {guests} regular guests went quiet, **{stake}** so'm a month at stake. "
          "Biggest reason: **{top}** ({top_guests} guests, {top_money} a month). {held} students are away for the break: "
          "we send them nothing now.\n\nNext: plan a campaign for \"{top}\", with a control group.",
}
TITLE = {
    "en": {1: "Price switch", 2: "Taste match", 3: "Quiet here, active elsewhere", 12: "Moved, not left",
           16: "The dish that vanished", 14: "The big table", 21: "Away, not gone"},
    "uz": {1: "Narx sababli ketgan", 2: "Ta'mi mos mehmon", 3: "Bu yerda jim, boshqa joyda faol", 12: "Ko'chgan, ketmagan",
           16: "Yo'qolgan taom", 14: "Katta dasturxon", 21: "Ta'tilda, ketmagan"},
    "ru": {1: "Ушёл из-за цены", 2: "Совпадение вкуса", 3: "Здесь молчит, там заказывает", 12: "Переехал, а не ушёл",
           16: "Пропавшее блюдо", 14: "Большой стол", 21: "Уехал, а не ушёл"},
}
QUESTION = {
    "en": {},
    "uz": {"Did he go to a rival?": "Raqobatchiga o'tdimi?", "Did his life change?": "Hayoti o'zgardimi?",
           "Did we change something?": "Biz nimanidir o'zgartirdikmi?",
           "Did the restaurant change something?": "Restoran nimanidir o'zgartirdimi?"},
    "ru": {"Did he go to a rival?": "Ушёл к конкуренту?", "Did his life change?": "Изменилась жизнь?",
           "Did we change something?": "Мы что-то изменили?",
           "Did the restaurant change something?": "Ресторан что-то изменил?"},
}
WHY = {
    "en": {1: "Stopped here; orders the same dish at a rival for less",
           2: "Orders plov at two places, never at the third that delivers to them",
           3: "Overdue here by their own rhythm, still ordering elsewhere",
           12: "Moved home; another branch can reach the new address",
           16: "Their usual dish was on the stop list at their usual time",
           14: "Host a big order about once a month; the next one is due",
           21: "Students away for the winter break: hold, welcome back later"},
    "uz": {1: "Bu yerda to'xtadi; xuddi shu taomni raqobatchida arzonroq olyapti",
           2: "Oshni ikki joydan oladi, o'ziga yetkazadigan uchinchisidan hech qachon",
           3: "O'z ritmiga ko'ra kechikdi, boshqa joyda buyurtma berishda davom etyapti",
           12: "Uyi ko'chdi; yangi manzilga boshqa filial yetkazib bera oladi",
           16: "Odatdagi taomi odatdagi vaqtida stop-listda edi",
           14: "Oyiga bir marta katta buyurtma beradi; navbatdagisi yaqin",
           21: "Talabalar qishki ta'tilda: hozir yubormaymiz, keyin kutib olamiz"},
    "ru": {1: "Перестал заказывать; берёт то же блюдо у конкурента дешевле",
           2: "Берёт плов в двух местах, но не в третьем, которое к нему доставляет",
           3: "Просрочил свой ритм здесь, но заказывает в другом месте",
           12: "Переехал; новый адрес обслуживает другой филиал",
           16: "Его обычное блюдо было в стоп-листе в его обычное время",
           14: "Раз в месяц делает большой заказ; следующий скоро",
           21: "Студенты на зимних каникулах: сейчас не пишем, встретим позже"},
}
OFFER = {
    "en": {"price_ladder": "Their dish at the rival's price minus 1,000, a second step after 7 silent days",
           "first_order": "A first-order code at the new restaurant (consent only)",
           "usual_dish": "Their usual dish, an hour before their usual time",
           "reminder": "A reminder, no discount",
           "free_delivery": "Free delivery from the nearest branch, no dish discount",
           "its_back": "\"It's back\" first; a code only as a second step",
           "pre_order": "15,000 off a pre-order of 150,000+, before the next big order is due",
           "hold": "Nothing now; a welcome-back message after the break"},
    "uz": {"price_ladder": "Taomi raqobatchi narxidan 1 000 arzon, 7 kun jim bo'lsa ikkinchi qadam",
           "first_order": "Yangi restoranda birinchi buyurtma kodi (faqat roziligi bilan)",
           "usual_dish": "Odatdagi taomi, odatdagi vaqtidan bir soat oldin",
           "reminder": "Eslatma, chegirmasiz",
           "free_delivery": "Eng yaqin filialdan bepul yetkazish, taomga chegirma yo'q",
           "its_back": "Avval \"Yana bor\" xabari; kod faqat ikkinchi qadamda",
           "pre_order": "150 000+ oldindan buyurtmaga 15 000 chegirma, katta buyurtmasidan oldin",
           "hold": "Hozir hech narsa; ta'tildan keyin \"Xush kelibsiz\" xabari"},
    "ru": {"price_ladder": "Его блюдо по цене конкурента минус 1 000, второй шаг через 7 дней тишины",
           "first_order": "Код на первый заказ в новом ресторане (только с согласия)",
           "usual_dish": "Его обычное блюдо, за час до обычного времени",
           "reminder": "Напоминание без скидки",
           "free_delivery": "Бесплатная доставка из ближайшего филиала, без скидки на блюдо",
           "its_back": "Сначала «Снова в меню»; код только вторым шагом",
           "pre_order": "15 000 скидки на предзаказ от 150 000, до следующего большого заказа",
           "hold": "Сейчас ничего; после каникул сообщение «С возвращением»"},
}


def _home_card(c: dict) -> dict:
    """A scenario card with the home restaurant's own guests and money (the network serves several restaurants)."""
    h = c.get("home")
    if not h:
        return c
    return {**c, "guests": h["guests"], "reachable": h["reachable"],
            "money_30d": h["money_30d"] if c.get("goal") != "away" else c.get("money_30d")}


def _mln(v: float) -> str:
    v = float(v or 0)
    if v >= 1e9:
        return f"{v / 1e9:.2f} mlrd".replace(".", ",")
    return f"{v / 1e6:.0f} mln" if v >= 1e7 else f"{v / 1e6:.1f} mln".replace(".", ",")


def _num(v: float) -> str:
    return f"{int(round(float(v or 0))):,}".replace(",", " ")


def today(lang: str = "uz") -> dict:
    sm = _summary()
    if not sm.get("scenarios"):
        return {"error": "no data yet", "simulated": bool(sm.get("simulated"))}
    sc = [_home_card(c) for c in sm["scenarios"]]
    active = [c for c in sc if c.get("goal") != "away" and c.get("guests")]
    held = sum(int(c.get("guests") or 0) for c in sc if c.get("goal") == "away")
    stake = sum(float(c.get("money_30d") or 0) for c in active)
    guests = sum(int(c.get("guests") or 0) for c in active)
    kept = 0.0
    for c in sc:
        r = c.get("result") or {}
        kept += float(r.get("net_kept_uzs") or 0)
    appr = _approvals()
    top = sorted(active, key=lambda c: -float(c.get("money_30d") or 0))
    actions = []
    L = lang if lang in TITLE else "en"
    for c in top[:3]:
        kind = ((c.get("example") or {}).get("offer") or {}).get("kind")
        actions.append({"scenario": c["id"], "title": TITLE[L].get(c["id"], c.get("title")),
                        "question": QUESTION[L].get(c.get("question"), c.get("question")),
                        "why": WHY[L].get(c["id"], c.get("question")), "guests": c.get("guests"),
                        "reachable": c.get("reachable"), "money_30d": c.get("money_30d"),
                        "offer": OFFER[L].get(kind, kind), "suggested_budget_uzs": 2_000_000})
    t = top[0] if top else {}
    brief = BRIEF.get(lang, BRIEF["en"]).format(
        rest=sm.get("restaurant") or "", guests=_num(guests), stake=_mln(stake),
        top=TITLE[L].get(t.get("id"), t.get("title", "")),
        top_guests=_num(t.get("guests")), top_money=_mln(t.get("money_30d")), held=_num(held))
    if lang == "ru":
        brief = brief.replace(" mlrd", " млрд").replace(" mln", " млн")
    return {"simulated": bool(sm.get("simulated")), "restaurant": sm.get("restaurant"), "as_of": sm.get("as_of"),
            "kpis": [{"id": "at_stake", "label": "Your money at stake per month", "value": round(stake), "unit": "UZS"},
                     {"id": "guests", "label": "Guests to win back", "value": guests, "unit": "guests"},
                     {"id": "kept", "label": "Kept so far (measured)", "value": round(kept, -3), "unit": "UZS"},
                     {"id": "campaigns", "label": "Campaigns approved", "value": len(appr), "unit": ""}],
            "on_hold": held, "actions": actions, "brief": brief}


# ------------------------------------------------------------------------------------------------ campaigns

def _plan_files() -> list[Path]:
    from ..delever import outreach as O

    pdir = VAR_DIR / O.PLANS
    if not pdir.exists():
        return []
    return sorted(pdir.glob("dlv_*_sc.json"), key=lambda f: f.stat().st_mtime, reverse=True)


def _result(p: dict) -> dict:
    from ..delever import scenarios as S

    if p.get("plan_id") != _week_plan():
        return {"status": "waiting", "note": "Results come 7 days after sending (simulated network: run the week)."}
    m = S.measure(p)
    if m.get("status") != "measured":
        return {"status": m.get("status", "waiting")}
    by = m.get("by_scenario") or {}
    lifts = [r for r in by.values() if r.get("lift_pp") is not None]
    t = sum(r.get("treated", 0) for r in lifts)
    c = sum(r.get("control", 0) for r in lifts)
    ot = sum(r.get("ordered_treated", 0) * r.get("treated", 0) for r in lifts) / t if t else None
    oc = sum(r.get("ordered_control", 0) * r.get("control", 0) for r in lifts) / c if c else None
    ci = None
    if ot is not None and oc is not None:   # pooled over the measured scenarios (each has its own control)
        se = math.sqrt(ot * (1 - ot) / t + oc * (1 - oc) / c)
        ci = [round((ot - oc - 1.96 * se) * 100, 1), round((ot - oc + 1.96 * se) * 100, 1)]
    return {"status": "measured", "treated": t, "control": c, "ordered_treated": ot, "ordered_control": oc,
            "lift_pp": round((ot - oc) * 100, 1) if ot is not None and oc is not None else None,
            "lift_ci95_pp": ci, "ci_note": "pooled over scenarios",
            "kept_uzs": round(sum(float(r.get("net_kept_uzs") or 0) for r in lifts), -3),
            "proven": sum(bool(r.get("proven")) for r in lifts), "scenarios_measured": len(lifts),
            "by_scenario": by}


def _status(p: dict, appr: dict, res: dict | None = None) -> str:
    if res and res.get("status") == "measured":
        return "measured"
    return "approved" if p["plan_id"] in appr else "draft"


def _brief_plan(p: dict, appr: dict) -> dict:
    res = _result(p) if p.get("plan_id") == _week_plan() else {"status": "waiting"}
    exp = (p.get("forecast") or {})
    return {"plan_id": p["plan_id"], "created_at": p.get("created_at"), "status": _status(p, appr, res),
            "scenarios": p.get("scenarios") or sorted({int(b["scenario"]) for b in p.get("by_offer", [])}),
            "budget_uzs": p.get("budget"), "treated": p.get("treated"), "control": p.get("local_control"),
            "held": p.get("hold"), "expected_net_uzs": exp.get("net_expected"),
            "approved_at": (appr.get(p["plan_id"]) or {}).get("approved_at"),
            "result": {k: res.get(k) for k in ("status", "lift_pp", "lift_ci95_pp", "kept_uzs", "proven",
                                              "scenarios_measured")}}


def campaigns() -> dict:
    appr = _approvals()
    out = []
    for f in _plan_files()[:30]:
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append(_brief_plan(p, appr))
    return {"campaigns": out, "simulated": bool(_synced().get("simulated"))}


def campaign(plan_id: str) -> dict:
    from ..delever import outreach as O
    from ..delever import scenarios as S

    p = O.load_plan(plan_id)
    appr = _approvals()
    res = _result(p)
    by: dict[int, dict] = {}
    for b in p.get("by_offer", []):
        k = int(b["scenario"])
        e = by.setdefault(k, {"scenario": k, "title": S.SCENARIOS[k]["title"], "goal": b.get("goal"), "treated": 0,
                              "control": 0, "expected_spend_uzs": 0.0, "expected_gain_uzs": 0.0, "money_30d": 0.0})
        side = "control" if b.get("control") else "treated"
        e[side] += int(b.get("guests") or 0)
        if not b.get("control"):
            e["expected_spend_uzs"] += float(b.get("exp_spend") or 0)
            e["expected_gain_uzs"] += float(b.get("exp_gain") or 0)
        e["money_30d"] += float(b.get("money_30d") or 0)
    held = [a for a in p.get("assignments", []) if a.get("hold")]
    if held:
        by.setdefault(21, {"scenario": 21, "title": S.SCENARIOS[21]["title"], "goal": "away", "treated": 0, "control": 0,
                           "expected_spend_uzs": 0.0, "expected_gain_uzs": 0.0, "money_30d": 0.0})["held"] = len(held)
    offers = [{k: o.get(k) for k in ("guest_ref", "scenario", "goal", "offer", "code", "send_at", "valid_until",
                                    "reach", "text_uz", "text_ru", "why", "exp_gain", "level", "product")}
              for o in (p.get("top_offers") or [])[:50]]
    return {**_brief_plan(p, appr), "restaurant": p.get("restaurant"), "simulated": bool(p.get("simulated")),
            "goal": p.get("goal"), "selected": p.get("selected"), "frequency_capped": p.get("frequency_capped"),
            "global_holdout": p.get("global_holdout"), "forecast": p.get("forecast"), "rules": p.get("rules"),
            "measurement": p.get("measurement"), "by_scenario": [by[k] for k in S.ORDER if k in by],
            "offers": offers, "send_list_url": f"/api/delever/send_list/{plan_id}.csv", "result": res}


def plan_campaign(body: dict) -> dict:
    from ..delever import scenarios as S

    s = settings()
    budget = int(body.get("budget_uzs") or 2_000_000)
    budget = max(100_000, min(budget, int(s["budget_month_uzs"]) or budget))
    ids = [int(x) for x in (body.get("scenarios") or []) if str(x).isdigit() and int(x) in S.SCENARIOS]
    md = float(body.get("max_discount") or s["max_discount"])
    md = max(0.0, min(md, float(s["max_discount"])))
    p = S.plan(budget=budget, goal="scenarios", max_level=md, only=ids or None, sender=_summary().get("restaurant"))
    if p.get("error"):
        return p
    return campaign(p["plan_id"])


def approve(plan_id: str) -> dict:
    from ..delever import outreach as O

    with _lock:
        O.approve(plan_id, dry_run=True)   # sending is not wired yet: always a dry run
    return {"plan_id": plan_id, "status": "approved", "dry_run": True,
            "send_list_url": f"/api/delever/send_list/{plan_id}.csv",
            "note": "Dry run: nothing was sent to guests. The send list is ready."}


# ------------------------------------------------------------------------------------------------ routes

@router.get("/me")
async def r_me():
    return _ok(await _run(me))


@router.get("/today")
async def r_today(lang: str = "uz"):
    return _ok(await _run(today, lang if lang in BRIEF else "en"))


def scenarios_view() -> dict:
    """The network summary plus each card's home share ("home") and labels in uz/ru/en ("i18n")."""
    sm = _summary()
    if sm.get("scenarios"):
        sm = {**sm, "i18n": {"title": TITLE, "question": QUESTION, "why": WHY, "offer": OFFER}}
    return sm


@router.get("/scenarios")
async def r_scenarios():
    return _ok(await _run(scenarios_view))


@router.get("/scenarios/{sid}/guests")
async def r_guests(sid: str, limit: int = 20):
    from ..delever import patterns as P
    from ..delever import scenarios as S

    def work():
        if not _synced().get("network"):
            return {"error": "no network data"}
        return S.guests(P.load(), sid, max(1, min(limit, 100)))

    try:
        return _ok(await _run(work))
    except (KeyError, ValueError) as e:
        return _ok({"error": f"unknown scenario {sid}: {e}"})


@router.get("/campaigns")
async def r_campaigns():
    return _ok(await _run(campaigns))


@router.get("/campaigns/{plan_id}")
async def r_campaign(plan_id: str):
    try:
        return _ok(await _run(campaign, plan_id))
    except (FileNotFoundError, ValueError) as e:
        return _ok({"error": str(e)})


@router.post("/campaigns/plan")
async def r_plan(request: Request):
    if not PLAN_LIMIT.allow(_client(request)):
        return _ok({"error": LIMIT_TEXT["en"]})
    body = await _body(request)
    return _ok(await _run(plan_campaign, body))


@router.post("/campaigns/{plan_id}/approve")
async def r_approve(plan_id: str):
    try:
        return _ok(await _run(approve, plan_id))
    except (FileNotFoundError, ValueError) as e:
        return _ok({"error": str(e)})


@router.get("/settings")
async def r_settings():
    return _ok(await _run(settings))


@router.post("/settings")
async def r_settings_post(request: Request):
    return _ok(await _run(update_settings, await _body(request)))


@router.post("/pilot-request")
async def r_pilot(request: Request):
    if not PLAN_LIMIT.allow(_client(request)):
        return _ok({"ok": False, "error": LIMIT_TEXT["en"]})
    body = await _body(request)
    rest = str(body.get("restaurant") or "").strip()[:120]
    name = str(body.get("contact_name") or "").strip()[:80]
    phone = "".join(ch for ch in str(body.get("phone") or "") if ch.isdigit() or ch == "+")[:20]
    if not rest or len(phone) < 7:
        return _ok({"ok": False, "error": "restaurant and phone are required"})
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    with _lock, open(VAR_DIR / PILOTS_FILE, "a", encoding="utf-8") as f:   # a manager's business contact, not a guest
        f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "restaurant": rest,
                            "contact_name": name, "phone": phone}, ensure_ascii=False) + "\n")
    return _ok({"ok": True})


@router.post("/chat")
async def r_chat(request: Request):
    from ..agent import chat as C

    body = await _body(request)
    msg = str(body.get("message") or "").strip()[:4000]
    hist = [{"role": h["role"], "content": str(h.get("content") or "")[:8000]} for h in (body.get("history") or [])[-12:]
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content")]
    lang = body.get("lang") if body.get("lang") in ("uz", "ru", "en") else "uz"
    if not msg:
        return _ok({"error": "empty message"})
    gen = C.stream(msg, hist, lang) if CHAT_LIMIT.allow(_client(request)) else C.refuse(LIMIT_TEXT[lang])
    return StreamingResponse(gen, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def _body(request: Request) -> dict:
    try:
        b = await request.json()
        return b if isinstance(b, dict) else {}
    except Exception:
        return {}
