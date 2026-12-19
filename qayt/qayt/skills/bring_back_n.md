# Bring back N guests
description: Owner names a target ("bring back 50 guests this week"); find the cheapest plan that reaches it and show the cost per extra return.

## When
"50 ta mehmonni qaytar", "верни 50 гостей", "bring back N".

## Steps
1. `guardrails`.
2. `plan_campaign` with `bring_back_n=N` (goal `sleeping` unless the owner names VIPs or one-time guests).
3. If the result says the target is out of reach within the cap or the margin floor, say so and show the most
   the plan can deliver (expected returns at the cap) — do not raise discounts above the max.
4. Report: expected extra returns (vs control), spend, net profit, cost per extra return, channels, control size.
5. Compare with the sweet spot from the same result: "the most profitable size is X so'm for Y returns".
6. Offer `request_campaign_launch` for the plan_id; only on the owner's yes.

## Notes
- Extra returns are causal (above what would happen anyway). Guests who would come anyway get no discount.
- SMS and calls only 09:00–18:00 with consent; push and Telegram are free and preferred.
