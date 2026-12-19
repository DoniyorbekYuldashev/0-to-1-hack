# Refill core: notes (2026-12-19)

## Mindbox pivot (2026-12-19, evening)

Mentors asked for a Mindbox-style focus. AI interview calls are gone: wave 2, the "why guests left" report, problem
ranking, the "we fixed it" loop, `/whyleft`, `/api/winback/fix`, `/internal/outreach_result` and the voice demo were
removed. `../outreach_call/` is kept (tests pass) but unused. New campaigns use `OUTREACH_CHANNELS` (push, Telegram,
SMS). `CHANNELS` still lists `call`, because the history and the uplift encoding have it.

- **Quiet hours** (`refill/quiet/`): `plan.py` (forecast vs capacity → slots, discount-sensitivity tiers from the uplift
  model, offer depth under the floor/budget, cascade, cap, arms), `run.py` (dry-run send, simulated day, measurement),
  `simtruth.py` (hidden per-guest slot response), `report.py` (Uzbek brief lines/results).
  - Planning scale `SLOT_SCALE_PLAN = 0.30`, calibrated so expected ≈ true on the simulator.
  - **Arm-independent inclusion:** headroom and budget are checked before the arm is drawn, identically for every arm.
    Without it the local control was biased: measured −0.3 pp vs true +2.0 pp.
- **Campaigns store** (`refill/campaigns/`, `var/campaigns.sqlite3`): runs, per-guest rows and contacts for the
  cross-campaign frequency cap. `controls.py` holds the 5% global control (hash), the local-control rule (50/50 under
  2,000, else 90/10, off when proven; a rerun excludes its own run) and `FrequencyCap` (≤2 messages and ≤1 SMS per 7
  days, inclusive). `measure.py` has local and global effects, cannibalization, the margin guardrail and `earned()`.
- **Win-back** (`refill/winback/funnel.py`): lapse by rhythm → SMS with a unique code → local and global control → per
  segment results, saved in the campaigns store. `var/winback.sqlite3` is no longer used.
- Commands and the demo script: `../DEMO.md`.

## Status

Checkpoint target works on simulator data: `simulate` → `brief` → approve → dry-run launch, plus dashboard,
REST, MCP (stdio + HTTP), Telegram bot (console fallback), agent harness. `uv run pytest`: 49 passed (~1 min).

| Part | State |
|---|---|
| Data model (DuckDB, `refill/data/schema.sql`) | done; one DB file per source (simulator / delever / csv) |
| Simulator (12 months, 3 branches, 18k guests, hidden true uplift and capacity) | done |
| Adapters: simulator, Delever MCP (discover, mapping, allowlist, sync), CSV | done; Delever untested against the real server (no key yet) |
| Forecast (LightGBM Poisson, holidays, Ramadan/iftar) | done; daily WAPE ~8–10%, hourly ~22% |
| Capacity, quiet slots, peak risk | done; owner override via approval |
| Guest scoring + uplift (S-learner) | done; recovers simulator truth (tested on seeds 7, 11, 23) |
| Planner (budget / bring back N / max profit, margin floor, legal windows, 10% control, sweet spot) | done |
| Experiments (net effect vs control, bootstrap CI, wasted discount, Thompson sampling, "Refill earned") | done |
| Peak shaving | done |
| Growth vs CFO debate | rule-based numbers; Claude writes the 2–3 sentence verdict when credentials exist |
| Service recovery (new) | done: goal `service_recovery`, apology messages |
| Tools (18), MCP server, REST, approval gate | done |
| Agent harness (Claude, manual tool loop) | done; tested with a fake client only (no credentials on this machine) |
| Skills (6 playbooks in `refill/skills/`) | done |
| Outreach: push/Telegram local, SMS/call HTTP clients, resolver | done; dry-run tested; live delivery depends on Delever push tool and sibling services |
| Telegram bot | done; not tested against Telegram (no token on this machine) |
| Dashboard | done (Uzbek) |

## What the user must do

1. Claude: run `ant auth login` in your own terminal (browser sign-in to the Claude Console), or put
   `ANTHROPIC_API_KEY` in `refill/.env`. Then check: `uv run refill ask "bugun nima qilay?"`.
2. Telegram: put `TELEGRAM_BOT_TOKEN` in `.env`, run `uv run refill serve`, send `/start` to the bot.
3. Delever: put `DELEVER_MCP_KEY` in `.env` and follow the checklist below.
4. Keep `REFILL_DRY_RUN=1` until the demo really needs a live send.

## Delever adapter: morning checklist (once the key arrives)

1. `.env`: `DELEVER_MCP_KEY=...` (Bearer), optional `DELEVER_RESTAURANT_ID`, `DELEVER_MCP_URL`.
2. `uv run refill delever-discover`
   - connects with the official `mcp` SDK (Streamable HTTP), lists every tool;
   - writes `refill/data/delever_tools.json` (names, descriptions, JSON schemas, our `kind`: read / write / blocked);
   - writes `refill/data/delever_mapping.proposed.json` (best-guess tool per need, with candidates).
3. Copy the proposal to `refill/data/delever_mapping.json` and fix it by hand. For each need
   (`restaurant`, `branches`, `menu`, `orders`, `order_items`, `customers`, `customer_contact`, `stop_list`,
   `promo_create`, `push_send`):
   - `tool`: the Delever tool name;
   - `args`: fixed arguments; `{start}` / `{end}` (YYYY-MM-DD) are filled for the last 365 days;
   - `items_path`: dotted path to the list in the result (e.g. `data.items`); `page_param` + `page_start` if paginated;
   - `fields`: our column → dotted path in one item. Orders need at least `order_id, guest_ref, branch_id,
     created_at, status, subtotal_uzs, total_uzs`; `discount_uzs, promo_code, source, delivery_minutes` help.
   - `_settings`: `courier_cost_uzs`, `default_cost_ratio` (food cost share if the menu has no cost),
     `restaurant_name`, `margin_floor_pct`.
   - `_read_overrides`: list of tools our name rules mark as write but that only read (blocked stays blocked).
4. `uv run refill delever-sync` → `var/refill_delever.duckdb`. Guest ids that look like phone numbers are hashed
   (`dlv_h_…`, salt `REFILL_GUEST_SALT`); no phone number is stored.
5. `.env`: `REFILL_SOURCE=delever`, then `uv run refill train` and `uv run refill brief`.
   Without randomized campaigns in the real history, the uplift model trained on the simulator is used as a
   prior (the brief says so). The first real campaign keeps a 10% control and makes the model learn the
   restaurant's own uplift.
6. Consent: map `consent_sms`, `consent_push`, `consent_telegram` from customers if Delever has them. Without
   them, push/Telegram consent is inferred from the order source (app → push, bot → Telegram) and SMS/call stay
   off (no consent = no SMS/call, by law).
7. Contacts at send time: `customer_contact` (tool returning a phone for one customer). The resolver
   (`/internal/resolve_contact`) uses it only when `REFILL_DRY_RUN=0`; in dry-run it returns fake `+99800…`.
8. Push: map `push_send` and fill `PushChannel._deliver` in `refill/outreach/channels.py` (marked). Promo codes:
   map `promo_create` so codes exist in Delever before sending; both are write tools, so they run only through
   the approval gate (`kind=delever_write`).

Safety rules in code: read tools are free; write tools need an approved request; any tool whose name matches
delete/remove/destroy/drop/purge/... is blocked; unknown verbs count as write. The key is never logged.

Fallback if MCP is slow or incomplete: export CSVs (orders with `customer_id`, `created_at`, `branch_id`,
`total`, optional `source`) and run `uv run python -m refill.adapters.csv <folder>`; set `REFILL_SOURCE=csv`.

## Agent harness

- `refill/agent/harness.py`: Anthropic Python SDK, `claude-opus-5-5`, manual tool loop (needed for the approval
  gate and logging), adaptive thinking, effort `medium` for questions and `low` for the brief commentary,
  prompt caching on the stable system prompt + tools.
- Server-side refusal fallbacks are on (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`): if
  Claude declines, the API retries on a fallback model inside the same call. Remove both lines in `_create`
  if not wanted.
- Harness guardrails on top of the tools: argument check against each schema, budget above the daily cap
  refused, unknown tools refused, at most 16 tool calls and 10 turns per question, tool output capped at 12k chars.
- Every question, tool call (name, args, ms, ok) and answer goes to `var/agent_log.jsonl`.
- No credentials: `ask_or_fallback` answers simple questions (earned, slots, segments) from tools and says how
  to sign in. Analytics never import the LLM.

## Proposals for docs/ (coordinator)

1. **Contact resolver contract** (used by `outreach_sms` and `outreach_call`):
   `POST http://127.0.0.1:8700/internal/resolve_contact` body `{restaurant_id, guest_ref}` →
   `200 {"phone": "+998…"}` or `404`. Localhost only. If `REFILL_INTERNAL_TOKEN` is set, send it as
   `X-Refill-Token` or `?token=` (the sibling clients send no header, so put it in the URL:
   `SMS_CONTACT_RESOLVER_URL=http://127.0.0.1:8700/internal/resolve_contact?token=...`). Note: uvicorn's access
   log prints the query string; use the header if that matters.
2. **`/check` body gets a `"now"` field** (ISO time) from Refill, so channels judge quiet hours on the same clock.
3. **Opt-outs across channels**: today each channel keeps its own opt-out list. Proposal: channels post
   `{"event": "opt_out", guest_ref, channel}` to Refill, and Refill forwards it to the other channels when the guest
   asked to stop everything. Not built yet.
4. Prices: Refill reads `SMS_PRICE_UZS_PER_SEGMENT` (default 150), `CALL_PRICE_UZS_PER_MIN` (1200),
   `CALL_AVG_MIN` (1.5). Use the sibling sessions' researched prices; Cyrillic SMS are often 2 segments
   (the SMS service's `/estimate` is the source of truth; Refill counts 1 segment in planning).

## Decisions and assumptions

- **S-learner over T-learner for uplift.** On simulator truth the S-learner (one LightGBM with treatment,
  discount and channel features, monotone in discount) had MAE 0.022 vs 0.044 and Spearman 0.79 vs 0.53, and
  no winner's curse (the T-learner gave single guests 0.41 uplift where the true maximum is ~0.04).
  `REFILL_UPLIFT=t` switches back.
- Label: order within 7 days of the send, intention-to-treat (assigned, not delivered).
- Capacity = 97.5th percentile of delivered orders per hour over the last 120 days; quiet < 50% use, peak > 92%.
- Profit per guest = uplift × AOV × (margin − discount) − p0 × AOV × discount − channel cost. Guests likely to
  come anyway get no discount. Margin floor 35% in the demo restaurant (30% default).
- Growth view counts 35% of next-90-day value of a reactivated guest (LTV share); CFO view counts only the
  first order.
- Measurement: net effect = extra orders vs control × gross margin per order − all discounts − channel costs;
  bootstrap CI on the orders difference. Old campaigns without control: counterfactual from the no-contact model.
- Tests allow wider tolerance for call arms: calls are ~3% of past treated guests (~125 per discount arm).
- Time zone Asia/Tashkent everywhere; money in integer so'm. "Today" in the simulator = day after the last order.

## Known limits / left to do

- Real Delever data not seen yet: field mapping, consent fields, push tool all depend on the schemas.
- Agent and Telegram not run against the real services here (no credentials on this machine).
- The bot keeps chat history in memory only (last 3 exchanges per chat).
- Planning counts 1 SMS segment; Cyrillic texts may cost 2.
- `refill simulate` / `train` need the web server stopped (DuckDB single writer).
- The service-recovery effect is not in the simulator's truth (it uses the general uplift model); a real
  campaign with control will measure it.

## Wow features: research and estimates

Sources (mostly vendor blogs, so numbers are claims): Braze on QSR churn signals (frequency, smaller baskets,
shifted days and times), Talon.One on rewarding behaviour change instead of discounting orders that would happen
anyway, a 2026 JTAER paper on "silent attrition" after a bad experience, CloudKitchens on reorder reminders,
Braze/Delivery Hero on message timing.

Built:
- **Refill earned you**: net so'm vs control after discounts, with CI.
- **Wasted discount detector**: how much an old blast promo gave to guests who would have come anyway.
- **Growth vs CFO debate** on every plan; **budget curve** with the sweet spot.
- **Peak shaving**: pre-order invites to habitual peak guests, lost orders avoided, minutes saved.
- **Thompson-sampling test split** for the next discount test.
- **Service recovery** (new today, ~1 h): guests whose last order was 60+ min late or cancelled, 3–45 days ago,
  not back since, get an apology first (443 such guests in the demo; plan at 500k so'm: 255 contacted, +11
  extra returns, +0,3 mln so'm). `uv run refill brief --goal service_recovery`.

Next ideas, with effort:

| Idea | What | Effort |
|---|---|---|
| Habit timing | Nudge each guest on their own usual weekday and hour (from order history), no discount, before they are "late" | 2–3 h |
| Basket-drop signal | Flag regulars whose basket shrinks or who switch days, before recency says anything | 2 h |
| Margin- and capacity-aware dish | Offer the high-margin dish that the kitchen has spare capacity for in that slot, not only the favourite | 2 h |
| What-if slider on the dashboard | Owner drags budget / max discount and sees returns and profit live (planner exists) | 2 h |
| Weekly autopilot budget | Owner sets a weekly budget; Refill splits it by day with Thompson sampling and stops losing arms | 3 h |
| Second-order ladder | "3rd order: free somsa" for one-order guests via Telegram, measured vs control | 3–4 h |
| VIP referral codes | Personal codes for top guests; count friends' first orders | 3–4 h |
| Weather / football triggers | Rain or a big match shifts demand; adjust forecast and offers | 4 h + weather API |
| Review sentiment | Read reviews or ratings from Delever, add a bad-experience signal | 4–6 h, depends on data |
| Voice morning brief | Owner hears the brief in Uzbek in Telegram (any TTS; not Suhbo) | 3 h |
