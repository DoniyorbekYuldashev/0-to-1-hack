# Morning brief
description: Daily 09:00 brief for the owner: forecast, quiet and peak hours, who to bring back, the proposed campaign, CFO check, money earned.

## When
Every morning, or when the owner asks "what's today?", "bugun nima?", "что сегодня?".

## Steps
1. `guardrails` — know the limits before proposing anything.
2. `forecast_quiet_slots` (days=1) — today's orders per branch, quiet slots (spare kitchen capacity), peak slots.
3. `guest_segments` — how many sleeping / VIP-at-risk guests there are.
4. `plan_campaign` with the owner's usual budget (default 1 000 000 so'm, goal `sleeping`).
5. `debate_plan` with the same budget — Growth wants reach, CFO checks margin floor, cannibalization, fatigue.
6. If there are peak slots above ~90%: `peak_shaving` for today.
7. `qayt_earned` — the honest counter (vs control, after discounts).
8. `request_campaign_launch` with the plan_id — this only creates a pending approval.

## Output (Uzbek, ≤ 12 lines)
- Date and forecast (orders, by branch).
- 🟢 best quiet slot with spare capacity; 🔴 peak slots and the peak-shaving line if any.
- The plan: guests contacted + control, expected extra returns, net profit, channels, discounts.
- One CFO line and one Growth line.
- 💰 "Qayt sizga topib berdi" figure.
- End with: "Ishga tushiraymi?" and the approval id.

## Never
- Never say messages were sent. Never exceed the daily budget cap. Never drop the control group.
