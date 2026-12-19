# Delever data structure and how Refill uses it

Read through `mcp.delever.uz` with **read-only tools only** on 2026-12-19. Machine-readable version:
`refill/refill/data/delever_schema.json`. This page lists field names and types, never customer values.

## Rules in code

| Rule | Where |
|---|---|
| Only exact allowlisted `get_*` / `search_*` tools can be called. Every write and delete tool (`update_*`, `upsert_*`, `create_*`, `delete_*`, `activate_product`, `deactivate_product`, password changes) is refused, even after owner approval. | `refill/delever/guard.py`, `adapters/delever_mcp.py`, `agent/approval.py` |
| Reads that return secrets, staff or bulk personal data are never called: `get_tg_bot`, `get_bot_settings`, `get_kiosk(s)`, `get_website_settings*`, `search_shipper_users`, `get_courier_report`, `search_clients`, `get_client`. | `guard.NEVER_READ` |
| Names, phones, addresses and order comments are dropped in memory during sync. Guests are stored as `dlv_` + salted HMAC of the Delever client id. Shared aggregator accounts (one client id behind many people, e.g. "UZUM Tezkor") are flagged `guest_pseudo` and excluded from guest analysis. | `refill/delever/sync.py` |
| Real data stays in `refill/var/` (git-ignored) and on the local dashboard only (`/delever`). The public site does not proxy it. | `.gitignore`, `site/` proxy |

## Tools used and what they give

| Tool | Grain | Key fields | Personal fields (dropped) |
|---|---|---|---|
| `get_restaurant` | tenant | name, crm, working hours, currency, rating | — |
| `get_branches` | branch | id, name, location, open/close time, menu_id, order_type_ids, is_active | — |
| `get_sources` | order source | type: bot, ios, android, website, admin_panel, kiosk, hall, aggregator | — |
| `get_order_types`, `get_payment_types` | reference | delivery / self-pickup / hall / aggregator; cash / card / online | — |
| `search_orders` (100/page) | order header | order_id, client_id, branch_id, status_id, **source**, order_amount, created_at | client_name, client_phone_number, to_address |
| `get_branch_orders_with_products` (50/page, per branch) | order + lines | delivery_type, payment_type, order and line **discounts** (with names), products (id, name, qty, unit price, total), modifiers | client_name, client_phone_number, to_address, comment |
| `get_order_report` (100/page) | finished/cancelled order | kitchen and courier timings, discount names, utm fields; filter by `customer_id` gives one guest's whole history | client_name, client_phone, courier_name, order_comment |
| `get_main_report`, `get_branch_report`, `get_order_daily_report` | day / branch | totals by order type, by source, by payment type | — |
| `get_menu`, `get_menu_products` | menu / product | prices per aggregator, hall price, **stop list** (`is_active=false`), schedules | — |

Conventions:
- Money is integer UZS.
- A business day runs 05:00 to 05:00 Tashkent, and a date without a time means 05:00.
- `discount_price` values are negative.
- `order_amount` is net of the order discount. Line `total_amount` is net of the line discount.
- Statuses seen: `e665273d…` finished, `b5d1aa93…` cancelled.

## Mapping to Refill

| Refill table | From |
|---|---|
| `dlv_orders` | order + header: branch, created_at, business_day, hour, status, channel (aggregator / own), aggregator name, own channel (telegram, app, website, call_center, kiosk, hall), total, subtotal, order and line discounts, discount names, guest_ref, guest_pseudo |
| `dlv_items` | order lines: product_id, name, qty, unit price, line total, line discount |
| `dlv_branches`, `dlv_stoplist`, `dlv_meta` | branches; current stop list per branch menu; sync metadata |
| `orders`, `guests`, `order_items`, `menu_items`, `branches`, `restaurants` | the same data in Refill's canonical model, so the existing agent (forecast, quiet hours, win-back) runs on it. Guests are reachable only through own channels (bot → Telegram, app → push). Aggregator guests and shared accounts are never contacted. |

## Built on top

| Module | What it does |
|---|---|
| `delever/patterns.py` | aggregator vs own channel, quiet hours, drifting regulars, discount hunters vs full-price regulars, promo spikes, basket pairs, stop-list conflicts |
| `delever/routines.py` | each guest's habits (time of day, usual dish, own channel; each restaurant in network mode) with their own rhythm; which went quiet while the guest still orders ("gap") or everywhere ("lapsed") |
| `delever/offers.py` | per guest the best offer within a budget, chance to order anyway, extra chance from the offer, payoff range, chance it pays off, control groups |
| `delever/outreach.py` | personal promo code, message in Uzbek and Russian, send time 09:00-18:00, send list CSV (dry-run), measured result vs control after the next sync |

## Run it

On the laptop, in the `refill` folder (PowerShell):

```powershell
uv run refill delever-login
```

This opens Delever sign-in in the browser. You sign in yourself, and the tokens stay in `var/`.

```powershell
uv run refill delever-sync --days 60
```

This makes about 110 read calls per synced day and takes about 15-25 minutes. 60 days give habits enough visits to have a rhythm.

```powershell
uv run refill delever-patterns
```

```powershell
uv run refill delever-offers --budget 2000000
```

The dashboard page is `http://127.0.0.1:8700/delever`. For a demo without signing in, run `uv run refill delever-sync --fixture`, which uses fake people and fake numbers in the real data shape.
