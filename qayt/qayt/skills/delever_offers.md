# Delever offers (real data)
description: Find patterns in the restaurant's real Delever orders and build personal offers within a budget, with the chance each works and the plan's payback.

## When
"Delever ma'lumotlari bo'yicha taklif", "real data", "по реальным данным", "1 mln so'mni qanday sarflaymiz?",
"who should get a discount", or any question about this restaurant's real guests, hours or channels.

## Steps
1. `delever_status` — is real data synced (restaurant, period, orders). If not: tell the owner to run
   `uv run qayt delever-login` then `uv run qayt delever-sync`, and stop.
2. `delever_patterns` — lead with 2-3 findings that matter for money: aggregator share and guests who already
   order both ways; branches idle at the same hours; drifting regulars; full-price regulars who need no discount.
3. `delever_plan_offers` with the owner's budget (default 2 000 000 so'm) and goal (best unless asked).
   Report: guests selected, expected extra orders (range), expected net payback (range), chance it pays off,
   break-even text, how much of the budget it uses and why the rest stays unspent (more discount would lose money),
   and the comparison with "15% to everyone".
4. Be honest about what is measured and what is assumed: the "orders anyway" model is trained on this restaurant's
   own history (quote the backtest AUC); the offer effect is a prior from public randomized tests until the local
   control group measures it; aggregator commission is an assumption the owner should set.
5. Mention control: local control inside the plan + 5% of all guests held out for good.
6. Nothing is sent from here and Delever is read-only for Qayt. Sending goes through the owner's own channels
   (Telegram bot / app push) after approval.
