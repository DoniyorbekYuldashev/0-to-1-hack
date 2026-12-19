# Peak shaving
description: When a branch will be overloaded, invite habitual peak-hour guests to pre-order earlier, so fewer orders are lost and delivery is faster.

## When
A peak slot ≥ ~90% of kitchen capacity in the forecast, or the owner asks "kechqurun tig'iz bo'ladimi?".

## Steps
1. `forecast_quiet_slots` (days=1 or 2) — peak slots and capacity per branch.
2. If a branch capacity looks wrong, ask the owner; `request_capacity_override` only with their number.
3. `peak_shaving` for the day — guests who usually order in that peak, expected orders shifted earlier, lost
   orders avoided, delivery time before/after, cost of the pre-order discount.
4. Recommend it only if lost orders avoided × margin > discount cost, or if delivery time is the owner's priority;
   otherwise say "not worth it today".
5. Messages go before the peak (push/Telegram), never inside 18:00–09:00 for SMS/calls.

## Output
Branch, peak hours, guests invited, ~orders shifted, ~losses avoided, minutes saved, net so'm.
