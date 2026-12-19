# Win-back
description: Bring lapsed guests back with a unique SMS promo code, measured per segment vs a control group.

## When
"Uxlab qolganlarni qaytar", "верни ушедших гостей", "win-back results?".

## Steps
1. `winback_summary` — the latest run: lapsed guests by their own rhythm (3x+ their usual gap), abrupt vs fading.
2. Report the return rate vs the local control per segment with the 90% interval, extra returns, cost per returned
   guest and the guardrail (margin of campaign orders vs the floor). If the interval crosses zero: "not proven yet".
3. To plan a new wave use `plan_campaign` (goal `sleeping`) and `request_campaign_launch` (approval only).

## Never
- No calls: the interview calls were removed. Never promise a discount above the max. Never drop the control group.
