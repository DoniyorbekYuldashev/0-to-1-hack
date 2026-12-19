# Quiet hours
description: Fill tomorrow's (or today's) quiet hours per branch with time-limited offers to discount-sensitive guests, measured vs control groups.

## When
"Bo'sh soatlarni to'ldir", "ertaga qaysi soatlar bo'sh?", "заполни пустые часы", "quiet hours tomorrow", or the
morning brief shows a branch below ~50% load.

## Steps
1. `guardrails` — margin floor, max discount, daily budget cap, frequency cap.
2. `quiet_hours_plan` (day=tomorrow unless the owner says today; the owner's budget, default 1 000 000 so'm).
   Per branch it gives the quiet slot (forecast vs kitchen capacity), offers, expected extra orders and margin.
3. Explain who gets an offer: guests near the branch whose order habits fit the slot AND who are discount-sensitive
   (uplift model: high / medium). Guests who would order anyway or do not react get nothing: that is the margin saved.
4. Mention the safeguards: never past 85% of capacity in a slot hour, stop-list dishes never offered, push first,
   then Telegram, SMS only when unreachable elsewhere (09:00–18:00), ≤2 messages and ≤1 SMS per guest a week.
5. Control: local control (50/50 small, 90/10 large, off once proven) + the 5% global control.
6. `request_quiet_hours_launch` with the plan_id — creates a pending approval only.
7. After the slot: `quiet_hours_results` — extra orders in the slot vs control (95% interval), cannibalization
   (orders that moved from other hours at full price), extra margin after discounts, guardrail margin.

## Output (Uzbek, ≤ 12 lines)
- One line per branch: "Ertaga 15:00–18:00 Chilonzor ~31% yuklamada: 1 455 ta taklif, kutilgan +49 buyurtma, +2,0 mln so'm marja".
- Who and why (sensitivity tiers), margin saved on guests who get no discount.
- Expected total, cannibalization, spend.
- End with "Tasdiqlaysizmi?" and the approval id.

## Never
- Never say offers were sent before approval. Never offer a dish on the stop-list. Never motivate a branch at capacity.
