# Delever network scenarios (simulated network)
description: Find guests the network explains (went to a rival, life changed, the restaurant changed something) and give each a personal offer within budget, measured against control.

## When
"raqobatchiga ketgan mijozlar", "who left for a rival", "почему гость пропал", "scenarios", "ssenariylar",
"price gap", "stop list cost us", "New Year tables", "students on holiday", or any question about guests who went
quiet while still eating out.

## Steps
1. `delever_status`. If it does not say `simulated` and `network`, tell the owner the scenarios need the network
   view: `uv run refill delever-sync --fixture network` (invented restaurants, guests and numbers). Stop.
2. `delever_scenarios`. Lead with the three questions the agent asks about a quiet guest:
   - did he go to a rival? (1 price switch, 3 quiet here / active elsewhere, 2 taste match for another member);
   - did his life change? (12 moved, 14 the big table, 21 away for the school break);
   - did the restaurant change something? (16 the dish that vanished from the stop list).
   For each: guests, reachable, money at stake per month, one example guest's reason, the offer.
3. Say why the offers differ: a price matched to what he pays elsewhere (with a ladder that stops), free delivery
   from the nearest branch (no dish discount), "it's back" before any code, a pre-order before the gathering, and
   no spend at all for guests who are away. A discount is the last tool, not the first. When a guest now eats
   somewhere dearer (Chain F is 13% dearer than home), price was not the reason: never a price cut, at any step.
   `delever_scenarios` lists each restaurant's menu price against home.
4. `delever_scenario_guests` for the list, `delever_switch_card` for one guest, `delever_price_gap` for prices.
5. `delever_plan_offers` with goal `scenarios` (or one scenario goal) and the owner's budget: per scenario a local
   control group, a 5% global holdout, one scenario per guest, nothing new within 7 days, partner offers only with
   consent, sends 09:00-18:00. `delever_send_list` gives codes and texts (dry-run); `delever_measure` the result.
6. Be honest: this is a simulated network. Rates are invented; the result shows how the measurement works, not
   what a real restaurant will get. Guests who order elsewhere only via aggregators cannot be linked (no phone):
   say how many quiet regulars stay unexplained. Never name another restaurant to a guest.
