# Why
description: Explain a number or a decision (why this guest, why this discount, why this channel, why so few) from tool data.

## When
"Nega?", "почему?", "why did you pick SMS?", "why only 600 guests?".

## Steps
1. Find the object of the question: a guest (`explain_guest`), a plan (`plan_campaign` again with the same inputs),
   a slot (`forecast_quiet_slots`), a campaign (`campaign_results`).
2. Name the 2–3 drivers that matter, in plain words:
   - return chance without an offer (p0) vs with an offer (uplift);
   - discount cost on guests who would come anyway;
   - channel cost and legal window (SMS/call 09:00–18:00, consent, 1 promo per 7 days);
   - margin floor and the daily budget cap;
   - kitchen capacity: offers go to quiet hours, not peaks.
3. If the answer is "the model is unsure" (wide interval, few past campaigns, prior from the simulator), say so.

## Style
Short. One sentence per driver. Numbers from tools only.
