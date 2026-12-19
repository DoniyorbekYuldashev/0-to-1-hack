"""Telegram bot for the restaurant owner (aiogram 3).

- 09:00 Asia/Tashkent: the morning brief in Uzbek with [Ishga tushir] [O'zgartir] [Yo'q].
- /brief, /earned, /slots, /approvals, /help; any other text goes to the agent (Claude) or a fallback.
- Only the owner's chat can approve. Owner = TELEGRAM_OWNER_CHAT_ID, or the first chat that sends /start
  (saved to var/telegram_owner.json) when the variable is not set.
- No TELEGRAM_BOT_TOKEN: a console version of the same flow runs instead.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

from ..agent import approval
from ..agent.log import log_event
from ..config import TZ, VAR_DIR, env

OWNER_FILE = VAR_DIR / "telegram_owner.json"
BUDGETS = [500_000, 1_000_000, 2_000_000, 3_000_000]
_history: dict[int, list[dict]] = {}


def owner_id() -> int | None:
    v = env("TELEGRAM_OWNER_CHAT_ID")
    if v and v.strip().lstrip("-").isdigit():
        return int(v)
    if OWNER_FILE.exists():
        return int(json.loads(OWNER_FILE.read_text(encoding="utf-8"))["chat_id"])
    return None


def _claim_owner(chat_id: int) -> None:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    OWNER_FILE.write_text(json.dumps({"chat_id": chat_id}), encoding="utf-8")
    log_event("telegram_owner_claimed", {"chat_id": chat_id})


def _brief_sync(budget: int, goal: str = "sleeping") -> dict:
    from ..analytics import models
    from .brief import build_brief

    models.train_all()
    use_llm = env("REFILL_BRIEF_LLM", "1") != "0"
    return build_brief(budget_uzs=budget, goal=goal, use_llm=use_llm)


def _dlv_mode() -> bool:
    from ..agent.harness import agent_mode

    return agent_mode() == "delever"


def _tg(text: str) -> str:
    """Markdown from the agent -> plain Telegram text (no ** or backticks)."""
    return (text or "").replace("**", "").replace("`", "")


def _dlv_brief() -> dict:
    """Morning brief on the seven scenarios: the money at stake, the top reasons, one button per action."""
    from ..web.app_api import _mln, _num, today

    t = today("uz")
    if t.get("error"):
        return {"text": "Ma'lumot hali yo'q: Delever sinxronlanmagan.", "actions": []}
    k = {x["id"]: x["value"] for x in t["kpis"]}
    lines = [("🧪 Simulyatsiya qilingan tarmoq\n" if t.get("simulated") else "") + f"☀️ {t.get('restaurant') or ''}",
             f"Xavf ostida: {_mln(k.get('at_stake'))} so'm/oy · {_num(k.get('guests'))} mehmon",
             f"Isbotlangan natija: {_mln(k.get('kept'))} so'm (nazorat guruhiga nisbatan)", ""]
    for i, a in enumerate(t["actions"], 1):
        lines.append(f"{i}. {a['title']}: {_num(a['guests'])} mehmon, {_mln(a['money_30d'])} so'm/oy\n   {a['why']}")
    if t.get("on_hold"):
        lines.append(f"\n⏸ {_num(t['on_hold'])} talaba ta'tilda: ularga hozir hech narsa yubormaymiz.")
    return {"text": "\n".join(lines), "actions": t["actions"]}


def _dlv_plan(scenario: int, budget: int) -> dict:
    from ..web.app_api import plan_campaign

    return plan_campaign({"budget_uzs": budget, "scenarios": [scenario]})


def _dlv_plan_text(c: dict) -> str:
    from ..web.app_api import _mln, _num

    if c.get("error"):
        return f"⚠️ {c['error']}"
    f = c.get("forecast") or {}
    rows = "\n".join(f" • {b['title']}: {_num(b.get('treated'))} taklif, {_num(b.get('control'))} nazorat"
                     + (f", {_num(b['held'])} kutadi" if b.get("held") else "") for b in c.get("by_scenario", []))
    capped = f"\n{_num(c['frequency_capped'])} mehmon 7 kunlik limit sababli chiqarildi." if c.get("frequency_capped") else ""
    ch = f.get("chance_pays_off")
    return (f"📋 Reja (qoralama) {c['plan_id']}\n{rows}\n"
            f"Kutilgan sof foyda: {_mln(f.get('net_expected'))} so'm"
            + (f" (oralig'i {_mln(f.get('net_p10'))} … {_mln(f.get('net_p90'))})" if f.get("net_p10") is not None else "")
            + (f", o'zini oqlash ehtimoli {ch:.0%}" if isinstance(ch, (int, float)) else "")
            + f".{capped}\nXabarlar faqat 09:00–18:00 da, nazorat guruhi bilan.")


def _launch_text(res: dict) -> str:
    if res.get("status") != "executed":
        return f"⚠️ {res.get('error') or res.get('status')}"
    r = res.get("result", {})
    if "error" in r:
        return f"⚠️ {r['error']}"
    counts = ", ".join(f"{k}: {v}" for k, v in (r.get("results") or {}).items())
    dry = "\n🧪 Dry-run: hech kimga xabar yuborilmadi (REFILL_DRY_RUN=0 bo'lganda yuboriladi)." if r.get("dry_run") else ""
    return (f"✅ Ishga tushirildi: {r.get('contacted')} mehmon, {r.get('control')} nazoratda.\n"
            f"Natija: {counts}{dry}")


async def start_polling(handle_signals: bool = False) -> None:
    from aiogram import Bot, Dispatcher, F
    from aiogram.filters import Command, CommandStart
    from aiogram.types import (BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                               Message)

    token = env("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    bot = Bot(token)
    dp = Dispatcher()

    def kb_main(aid: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🚀 Ishga tushir", callback_data=f"go:{aid}"),
            InlineKeyboardButton(text="✏️ O'zgartir", callback_data=f"edit:{aid}"),
            InlineKeyboardButton(text="❌ Yo'q", callback_data=f"no:{aid}"),
        ]])

    def kb_budget(aid: str) -> InlineKeyboardMarkup:
        row = [InlineKeyboardButton(text=f"{b // 1000:,} ming".replace(",", " "), callback_data=f"bud:{aid}:{b}")
               for b in BUDGETS]
        return InlineKeyboardMarkup(inline_keyboard=[row[:2], row[2:]])

    def is_owner(chat_id: int) -> bool:
        return owner_id() == chat_id

    def kb_dlv(actions: list[dict]) -> InlineKeyboardMarkup:
        rows = [[InlineKeyboardButton(text=f"📋 {a['title']}: reja", callback_data=f"dplan:{a['scenario']}")]
                for a in actions[:3]]
        url = env("REFILL_PUBLIC_URL")
        if url:
            rows.append([InlineKeyboardButton(text="🌐 Ilovada ochish", url=url.rstrip("/") + "/app/")])
        return InlineKeyboardMarkup(inline_keyboard=rows)

    async def send_brief(chat_id: int, budget: int = 1_000_000) -> None:
        await bot.send_chat_action(chat_id, "typing")
        if await asyncio.to_thread(_dlv_mode):
            b = await asyncio.to_thread(_dlv_brief)
            await bot.send_message(chat_id, b["text"], reply_markup=kb_dlv(b["actions"]) if b["actions"] else None)
            log_event("telegram_brief_sent", {"chat_id": chat_id, "mode": "delever"})
            return
        b = await asyncio.to_thread(_brief_sync, budget)
        if not b.get("approval_id"):
            await bot.send_message(chat_id, b["text"])
            return
        await bot.send_message(chat_id, b["text"] + "\n\nIshga tushiraymi?", reply_markup=kb_main(b["approval_id"]))
        log_event("telegram_brief_sent", {"chat_id": chat_id, "approval_id": b["approval_id"], "budget": budget})

    @dp.message(CommandStart())
    async def on_start(m: Message):
        own = owner_id()
        if own is None:
            _claim_owner(m.chat.id)
            own = m.chat.id
        if own != m.chat.id:
            await m.answer("Bu bot restoran egasi uchun. / Этот бот только для владельца.")
            return
        await m.answer(f"Assalomu alaykum! Men Refill — mehmonlarni qaytaruvchi yordamchingiz.\n"
                       f"Har kuni 09:00 da ertalabki brif yuboraman.\nChat id: {m.chat.id}\n\n"
                       "/brief — brif hozir\n/earned — Refill topib bergan pul\n/slots — bo'sh va tig'iz soatlar\n"
                       "/quiet — bo'sh soatlarni to'ldirish\n/winback — uxlab qolganlarni qaytarish\n"
                       "/approvals — tasdiq kutayotganlar\nYoki savol yozing: «nega SMS?», «50 ta mehmonni qaytar»")

    @dp.message(Command("help"))
    async def on_help(m: Message):
        await on_start(m)

    async def _long(m: Message, msg: str) -> None:
        for i in range(0, len(msg), 3900):
            await m.answer(msg[i:i + 3900])

    @dp.message(Command("winback"))
    async def on_winback(m: Message):
        """Win-back report: lapsed guests -> SMS vs control groups (latest run)."""
        if not is_owner(m.chat.id):
            return
        from ..winback import report

        await _long(m, await asyncio.to_thread(lambda: report.text(report.build())))

    @dp.message(Command("quiet"))
    async def on_quiet(m: Message):
        """Quiet hours: the latest plan per branch and the latest results vs control groups."""
        if not is_owner(m.chat.id):
            return
        from ..campaigns import store as cstore
        from ..quiet import report as qreport
        from ..quiet.plan import KIND, latest_public

        def work() -> str:
            p = latest_public()
            run = cstore.latest(KIND)
            parts = [qreport.plan_text(p)] if p else ["Hali bo'sh soatlar rejasi yo'q: /brief yoki `uv run refill quiet`."]
            if run:
                parts.append(qreport.results_text(run["summary"]))
            return "\n\n".join(parts)

        await _long(m, await asyncio.to_thread(work))

    @dp.message(Command("brief"))
    async def on_brief(m: Message):
        if not is_owner(m.chat.id):
            return
        await send_brief(m.chat.id)

    @dp.message(Command("earned"))
    async def on_earned(m: Message):
        if not is_owner(m.chat.id):
            return
        from ..tools.registry import call
        from .brief import mln

        e = await asyncio.to_thread(call, "refill_earned")
        lines = [f"💰 Refill topib berdi: {mln(e['earned_uzs'])} so'm (nazorat guruhiga nisbatan, chegirmalardan keyin)"]
        for c in e.get("campaigns", [])[:5]:
            ci = f" [{mln(c['ci'][0])} … {mln(c['ci'][1])}]" if isinstance(c.get("ci"), list) else ""
            lines.append(f" • {c.get('name', c.get('campaign_id'))}: {mln(c.get('net_effect_uzs', 0))}{ci}")
        await m.answer("\n".join(lines))

    @dp.message(Command("slots"))
    async def on_slots(m: Message):
        if not is_owner(m.chat.id):
            return
        from ..tools.registry import call

        s = await asyncio.to_thread(call, "forecast_quiet_slots", {"days": 1})
        q = "\n".join(f" • {x['branch_id']} {x['from']}–{x['to']} (~{x['spare_orders']:.0f} bo'sh joy)"
                      for x in s["quiet_slots"][:5]) or " —"
        p = "\n".join(f" • {x['branch_id']} {x['from']}–{x['to']} ({int(x['max_util'] * 100)}%)"
                      for x in s["peak_slots"][:5]) or " —"
        await m.answer(f"🟢 Bo'sh soatlar:\n{q}\n🔴 Tig'iz:\n{p}")

    @dp.message(Command("approvals"))
    async def on_approvals(m: Message):
        if not is_owner(m.chat.id):
            return
        pend = await asyncio.to_thread(approval.pending)
        if not pend:
            await m.answer("Tasdiq kutayotgan narsa yo'q.")
            return
        for a in pend[-5:]:
            await m.answer(f"⏳ {a['kind']}: {a['summary']}", reply_markup=kb_main(a["approval_id"]))

    @dp.callback_query(F.data.startswith(("dplan:", "dok:", "dno:")))
    async def on_dlv_button(c: CallbackQuery):
        if not is_owner(c.message.chat.id):
            await c.answer("Faqat restoran egasi", show_alert=True)
            return
        action, arg = c.data.split(":", 1)
        if action == "dplan":
            await c.answer("Reja tuzilmoqda…")
            await bot.send_chat_action(c.message.chat.id, "typing")
            plan = await asyncio.to_thread(_dlv_plan, int(arg), 2_000_000)
            kb = None if plan.get("error") else InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"dok:{plan['plan_id']}"),
                InlineKeyboardButton(text="❌ Yo'q", callback_data=f"dno:{plan['plan_id']}")]])
            await c.message.answer(_dlv_plan_text(plan), reply_markup=kb)
        elif action == "dok":
            from ..web.app_api import approve

            res = await asyncio.to_thread(approve, arg)
            await c.answer("Tasdiqlandi")
            await c.message.edit_reply_markup(reply_markup=None)
            log_event("telegram_plan_approved", {"plan_id": arg, "by": c.from_user.id})
            await c.message.answer("✅ Tasdiqlandi. 🧪 Dry run: mehmonlarga hech narsa yuborilmadi, yuborish ro'yxati tayyor."
                                   + (f"\n{env('REFILL_PUBLIC_URL').rstrip('/')}{res['send_list_url']}"
                                      if env("REFILL_PUBLIC_URL") else ""))
        else:
            await c.answer("Bekor qilindi")
            await c.message.edit_reply_markup(reply_markup=None)
            await c.message.answer("❌ Bekor qilindi. Reja qoralama bo'lib qoladi.")

    @dp.callback_query(F.data.startswith(("go:", "no:", "edit:", "bud:")))
    async def on_button(c: CallbackQuery):
        if not is_owner(c.message.chat.id):
            await c.answer("Faqat restoran egasi", show_alert=True)
            return
        parts = c.data.split(":")
        action, aid = parts[0], parts[1]
        if action == "go":
            await c.answer("Ishga tushirilmoqda…")
            res = await asyncio.to_thread(approval.decide, aid, True, f"owner:telegram:{c.from_user.id}")
            await c.message.edit_reply_markup(reply_markup=None)
            await c.message.answer(_launch_text(res))
        elif action == "no":
            await asyncio.to_thread(approval.decide, aid, False, f"owner:telegram:{c.from_user.id}")
            await c.answer("Bekor qilindi")
            await c.message.edit_reply_markup(reply_markup=None)
            await c.message.answer("❌ Bekor qilindi. Ertaga yangi reja taklif qilaman.")
        elif action == "edit":
            await c.answer()
            await c.message.answer("Qancha byudjet? (so'm)", reply_markup=kb_budget(aid))
        elif action == "bud":
            budget = int(parts[2])
            await c.answer(f"{budget:,} so'm".replace(",", " "))
            await asyncio.to_thread(approval.decide, aid, False, "owner:telegram:edit")
            await c.message.edit_reply_markup(reply_markup=None)
            await send_brief(c.message.chat.id, budget)

    @dp.message(F.text)
    async def on_text(m: Message):
        if not is_owner(m.chat.id):
            return
        from ..agent.harness import ask_or_fallback

        await bot.send_chat_action(m.chat.id, "typing")
        hist = _history.setdefault(m.chat.id, [])
        answer = await asyncio.to_thread(ask_or_fallback, m.text, list(hist))
        hist += [{"role": "user", "content": m.text}, {"role": "assistant", "content": answer}]
        del hist[:-6]
        answer = _tg(answer)
        for i in range(0, len(answer), 4000):
            await m.answer(answer[i:i + 4000])

    async def daily_loop():
        hh, mm = (int(x) for x in (env("REFILL_BRIEF_TIME", "09:00") or "09:00").split(":"))
        while True:
            now = datetime.now(TZ)
            nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if nxt <= now:
                nxt += timedelta(days=1)
            await asyncio.sleep((nxt - now).total_seconds())
            own = owner_id()
            if own is not None:
                try:
                    await send_brief(own)
                except Exception as e:  # keep the loop alive
                    log_event("telegram_brief_failed", {"error": repr(e)})

    await bot.set_my_commands([BotCommand(command="brief", description="Ertalabki brif"),
                               BotCommand(command="earned", description="Refill topib bergan pul"),
                               BotCommand(command="slots", description="Bo'sh va tig'iz soatlar"),
                               BotCommand(command="approvals", description="Tasdiq kutayotganlar"),
                               BotCommand(command="quiet", description="Bo'sh soatlarni to'ldirish"),
                               BotCommand(command="winback", description="Uxlab qolganlarni qaytarish")])
    task = asyncio.create_task(daily_loop())
    log_event("telegram_bot_started", {"owner": owner_id()})
    try:
        await dp.start_polling(bot, handle_signals=handle_signals)
    finally:
        task.cancel()


def run_console() -> int:
    from .console import run_console_brief
    from ..agent.harness import ask_or_fallback

    print("TELEGRAM_BOT_TOKEN yo'q — konsol rejimi. (Telegram uchun tokenni refill/.env ga o'zingiz yozing.)\n")
    run_console_brief(prompt=True)
    hist: list[dict] = []
    while True:
        try:
            q = input("\nSavol (bo'sh qator — chiqish)> ").strip()
        except EOFError:
            break
        if not q or q.lower() in {"q", "quit", "exit", "chiqish"}:
            break
        a = ask_or_fallback(q, hist)
        print(a)
        hist += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        del hist[:-6]
    return 0


def run_bot() -> int:
    if not env("TELEGRAM_BOT_TOKEN"):
        return run_console()
    from ..analytics import models

    models.train_all()
    print("Refill Telegram bot ishga tushdi. To'xtatish: Ctrl+C")
    asyncio.run(start_polling(handle_signals=True))
    return 0
