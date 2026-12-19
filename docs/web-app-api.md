# Refill web app: pages and API contract

The manager's app lives at `/app/` and is a static single-page app (no build step): `refill/refill/web/static/app/`.
The server serves `/app/` → `static/app/index.html` and `/app/<file>` → `static/app/<file>`.
All data comes from the JSON endpoints below, under `/api/app/`. Money is integer UZS. Dates are ISO strings.
Every response can carry `"simulated": true`: the app then shows the banner "Simulated network: invented
restaurants, guests and numbers." on every page.

Errors: HTTP 200 with `{"error": "<text>"}` for expected problems (no data yet, unknown plan), HTTP 4xx/5xx otherwise.

## Pages

| Route (hash) | Page | Endpoints |
|---|---|---|
| `#/today` (default) | Today: money at stake, what to do now, approve | `me`, `today` |
| `#/scenarios` | The seven scenarios as cards; click → guests and offer | `scenarios`, `scenarios/{id}/guests` |
| `#/campaigns` | Campaigns: draft → approved → measured, result against control | `campaigns`, `campaigns/{id}`, `campaigns/plan`, `campaigns/{id}/approve` |
| `#/chat` | Chat with the Refill agent | `chat` (streamed) |
| `#/settings` | Budget, guardrails, connections | `settings`, `pilot-request` |

## Endpoints

### `GET /api/app/me`
```json
{"restaurant": "Demo Burger (simulated)", "simulated": true, "network": true, "as_of": "2026-12-20T03:30:00",
 "period": {"from": "2026-09-22", "to": "2026-12-20"}, "branches": 6, "currency": "UZS",
 "ai_ready": true, "delever_connected": false, "dry_run": true}
```

### `GET /api/app/today`
```json
{"simulated": true,
 "kpis": [{"id": "at_stake", "label": "Money at stake per month", "value": 1559000000, "unit": "UZS"},
          {"id": "guests", "label": "Guests to win back", "value": 7036, "unit": "guests"},
          {"id": "kept", "label": "Kept so far (measured)", "value": 12100000, "unit": "UZS"},
          {"id": "campaigns", "label": "Campaigns running", "value": 1, "unit": ""}],
 "actions": [{"scenario": 14, "title": "The big table", "why": "1,611 guests host a big order every ~28 days; New Year tables close 29-30 Dec",
              "guests": 1611, "money_30d": 428000000, "offer": "15,000 off a pre-order of 150,000+",
              "suggested_budget_uzs": 2000000}],
 "brief": "Short morning summary in plain words (markdown, 3-5 lines)."}
```
`actions` is sorted by money at stake; at most 3. The card's button calls `campaigns/plan` with that scenario.

### `GET /api/app/scenarios`
Same object as today's `/api/delever/scenarios`: `{network, simulated, restaurant, as_of, banner, restaurants[], scenarios[]}`.
Each scenario: `id, goal, title, question, guests, reachable, money_30d, groups{}, coverage{}, example{reason, facts, offer, text_uz, text_ru, timeline...}, result{...}`.
Read the live object for the full shape; render what is there and skip missing fields.
Extra fields from the app API:
- each card has `home: {guests, reachable, money_30d}`: this restaurant's own share. The network serves several
  restaurants (scenario 2 belongs to Chain E, scenario 3 is mixed), so the manager's numbers come from `home`.
- `i18n: {title, question, why, offer}`: labels per language (`uz`, `ru`, `en`), keyed by scenario id (title, why),
  by the English question text (question), or by `example.offer.kind` (offer).

### `GET /api/app/scenarios/{id}/guests?limit=20`
`{"scenario": 1, "title": "Price switch", "guests": 1112, "rows": [{"guest_ref": "dlv_…", "reason": "…", "facts": {…},
"money_30d": 335406, "offer": {…}, "reach": "telegram"}]}`
Guests are pseudonymous ids only. Never show phones or names (there are none).

### `GET /api/app/campaigns`
```json
{"campaigns": [{"plan_id": "p_…", "created_at": "…", "status": "draft|approved|measured", "scenarios": [1, 3],
                "budget_uzs": 2000000, "treated": 957, "control": 105, "held": 679, "expected_net_uzs": 2300000,
                "approved_at": null,
                "result": {"status": "measured", "lift_pp": 9.9, "kept_uzs": 11722000, "proven": 6,
                           "scenarios_measured": 6}}]}
```

### `GET /api/app/campaigns/{plan_id}`
The list fields plus: `by_scenario[]` ({scenario, title, goal, treated, control, held?, expected_spend_uzs,
expected_gain_uzs, money_30d}), `offers[]` (first 40: guest_ref, scenario, offer label, code, send_at, valid_until,
reach, text_uz, text_ru, why), `forecast` ({net_expected, net_p10, net_p90, chance_pays_off, extra_orders,
spend_expected, break_even_text}), `frequency_capped` (guests skipped: an approved offer in the last 7 days),
`global_holdout`, `rules`, `measurement`, `send_list_url` (CSV), and `result`: `{"status": "waiting", "note"}` or
`{"status": "measured", treated, control, ordered_treated, ordered_control, lift_pp, kept_uzs, proven,
by_scenario: {"1": {treated, control, ordered_treated, ordered_control, lift_pp, lift_ci95_pp: [lo, hi],
extra_orders, proven, net_kept_uzs}, "21": {held, ordered_while_held, …}}}`.

### `POST /api/app/campaigns/plan`
Body: `{"budget_uzs": 2000000, "scenarios": [1, 14], "max_discount": 0.20}` (`scenarios` empty = all).
Returns the new draft campaign (same shape as `campaigns/{plan_id}`).

### `POST /api/app/campaigns/{plan_id}/approve`
Returns `{"plan_id": "…", "status": "approved", "dry_run": true, "send_list_url": "/api/delever/send_list/<id>.csv"}`.
Dry run: nothing is sent to guests; the send list is ready to download.

### `GET /api/app/settings` and `POST /api/app/settings`
```json
{"budget_month_uzs": 10000000, "max_discount": 0.20, "margin_floor": 0.30, "freq_cap_days": 7,
 "send_window": [9, 18], "control_share": 0.05, "channels": {"telegram": true, "sms": false},
 "delever": {"connected": false, "how": "Pilot: we connect your restaurant with Delever for you"},
 "payments": {"click": "coming soon"}}
```
POST takes any subset of the editable fields and returns the full object.

### `POST /api/app/pilot-request`
Body: `{"restaurant": "…", "contact_name": "…", "phone": "…"}` → `{"ok": true}`. A manager asking to be connected.

### `POST /api/app/chat` (Server-Sent Events)
Body: `{"message": "…", "history": [{"role": "user|assistant", "content": "…"}], "lang": "uz|ru|en"}`.
Response: `text/event-stream`, one JSON object per `data:` line:

| `type` | Fields | Show |
|---|---|---|
| `status` | `text` | grey line ("Thinking…") |
| `tool` | `name`, `label` | a step chip ("Checking the seven scenarios") |
| `answer` | `text` (markdown) | the reply bubble |
| `error` | `text` | an error bubble |
| `done` | — | end |

Without AI credentials the server still answers with `answer` built from the data (`used_ai: false`).
