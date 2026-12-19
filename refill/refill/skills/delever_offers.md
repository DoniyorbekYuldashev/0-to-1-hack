# Delever offers (real data)
description: Find patterns in the restaurant's real Delever orders and build personal offers within a budget, with the chance each works and the plan's payback.

## When
"Delever ma'lumotlari bo'yicha taklif", "real data", "по реальным данным", "1 mln so'mni qanday sarflaymiz?",
"who should get a discount", or any question about this restaurant's real guests, hours or channels.

## Steps
1. `delever_status` — is real data synced (restaurant, period, orders). If not: tell the owner to run
   `uv run refill delever-login` then `uv run refill delever-sync`, and stop.
2. `delever_patterns` — lead with 2-3 findings that matter for money: guests who still order but dropped one habit
   (weekday lunch, a dish they always added, the own bot: `delever_routines`); aggregator share and guests who
   already order both ways; drifting regulars; full-price regulars who need no discount.
3. `delever_plan_offers` with the owner's budget (default 2 000 000 so'm) and goal (best unless asked; `routine`
   to bring back dropped habits only).
   Report: guests selected, expected extra orders (range), expected net payback (range), chance it pays off,
   break-even text, how much of the budget it uses and why the rest stays unspent (more discount would lose money),
   and the comparison with "15% to everyone".
4. Be honest about what is measured and what is assumed: the "orders anyway" model is trained on this restaurant's
   own history (quote the backtest AUC); the offer effect is a prior from public randomized tests until the local
   control group measures it; aggregator commission is an assumption the owner should set.
5. Mention control: local control inside the plan + 5% of all guests held out for good.
6. Nothing is sent from here and Delever is read-only for Refill. `delever_send_list` gives each guest's personal
   promo code, send time (09:00-18:00 only) and message in Uzbek and Russian; the restaurant creates the codes in
   Delever and sends through its own bot or app, only to guests who agreed to offers.
7. After the next sync, `delever_measure` gives the real result: who ordered with the offer vs the control group,
   with a 95% interval, extra orders and money kept. Until then, say the numbers are a forecast.
