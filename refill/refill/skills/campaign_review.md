# Campaign review
description: Measure what a past campaign really earned vs control, and flag discounts wasted on guests who would have come anyway.

## When
"Kampaniya qanday o'tdi?", "сколько принесла рассылка?", after a campaign window (7 days) ends.

## Steps
1. `list_campaigns` — find the campaign (by name or most recent).
2. `campaign_results` for it.
3. If it had a control group: report extra orders vs control with the confidence interval, net effect after all
   discounts and channel costs, and the best variant/channel.
4. If it had no control group (e.g. a blast promo): report claimed returns, how many would have come anyway
   (model counterfactual), and the wasted discount in so'm. Say clearly this is an estimate.
5. `experiment_allocation` — which discount level is most likely best; suggest the next test split.
6. `campaign_review` — every quiet-hours / win-back run: lift vs local control with the 95% interval, guardrail
   margin of campaign orders vs the floor, and whether the local control can be turned off (effect proven by the
   sample-size rule; the 5% global control keeps measuring).
7. `refill_earned` for the running total (own controls + the 5% global control).

## Style
Honest first: if the interval crosses zero, say "not proven yet" and how many more guests a test needs.
