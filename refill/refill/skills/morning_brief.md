# Morning brief
description: Daily 09:00 brief for the owner: forecast, quiet hours to fill tomorrow (per branch, approve?), peak hours, win-back, CFO check, money earned.

## When
Every morning, or when the owner asks "what's today?", "bugun nima?", "что сегодня?".

## Steps
1. `guardrails` — know the limits before proposing anything.
2. `forecast_quiet_slots` (days=1) — today's orders per branch, quiet slots (spare kitchen capacity), peak slots.
3. `quiet_hours_plan` (day=tomorrow, the owner's budget, default 1 000 000 so'm) — the main proposal: per branch
   the quiet slot, offers to discount-sensitive guests, expected extra orders and margin (see skill `quiet_hours`).
4. If there are peak slots above ~90%: `peak_shaving` for today.
5. `winback_summary` — one line on the latest win-back result vs control (if a run exists).
6. `refill_earned` — the honest counter: earlier campaigns vs their control + quiet hours / win-back vs the 5% global control.
7. `request_quiet_hours_launch` with the plan_id — this only creates a pending approval.

## Output (Uzbek, ≤ 12 lines)
- Date and forecast (orders, by branch).
- 🟢 one line per branch: "Ertaga 15:00–18:00 Chilonzor ~31% yuklamada: 1 455 ta taklif, kutilgan +49 buyurtma,
  +2,0 mln so'm marja"; 🔴 peak slots and the peak-shaving line if any.
- Who gets offers (sensitivity high/medium), margin saved on guests who would order anyway, control groups.
- Win-back line if any.
- 💰 "Refill sizga topib berdi" figure.
- End with: "Ishga tushiraymi?" and the approval id.

## Never
- Never say messages were sent. Never exceed the daily budget cap. Never drop the control group.
