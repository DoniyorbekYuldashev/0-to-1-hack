# Outreach channel contract (v1.2)

Every channel (push, telegram, sms, call) exposes the same small interface, so Refill's agent can pick a channel per
guest and the budget math can compare channels. Channels live in separate Python projects, so they exchange
**plain JSON-serializable dicts** (no shared imports). Field names below are exact.

v1.1 (early morning 2026-12-19) adds what the three builds agreed on: the contact resolver endpoint, `now` in `/check`,
optional request fields, the full reason list, opt-out events, and the dry-run cost rule.

### Changelog

- **v1.2 (2026-12-19, win-back funnel)**: request `purpose` (`offer` | `interview`); `restaurant_name` is used by the
  call too; `simulate.now` (dry-run clock) and `simulate` interview keys; Result `purpose`, interview outcomes and an
  `insight` object; channels post finished results to Refill (`POST /internal/outreach_result`); price defaults aligned
  (Refill's all-in call price is now `REFILL_CALL_PRICE_UZS_PER_MIN`, so it no longer shares a name with the call
  service's telephony-only `CALL_PRICE_UZS_PER_MIN`). Everything new is optional: v1.1 requests behave as before.
- v1.1: resolver, `now` in `/check`, reasons, opt-out events, dry-run cost rule.

## Channel interface

```python
class Channel:
    name: str                      # "push" | "telegram" | "sms" | "call"
    def estimate_cost(self, req: dict) -> int: ...          # UZS, before sending; 0 for variant "control"
    def check(self, req: dict, now: datetime) -> dict: ...  # {"allowed": bool, "reason": str | None}
    def send(self, req: dict) -> dict: ...                   # returns a Result (below); never raises on provider errors
    def status(self, request_id: str) -> dict: ...           # latest Result for that request
```

Each channel also ships an HTTP wrapper (FastAPI) with the same operations:
`POST /estimate`, `POST /check`, `POST /send`, `GET /status/{request_id}`, and `POST /events` (provider callbacks
and opt-out events). Ports: refill 8700, sms 8701, call 8702.

- `POST /check` body: the request, plus optional `"now"` (ISO time) sent by Refill so every service judges quiet
  hours on the same clock. Without `now`, the service uses its own clock.
- Extras are allowed and optional: sms `POST /render` (final text in the right language), call
  `GET /calls/{request_id}/transcript`.

## Request

```json
{
  "request_id": "uuid, idempotency key: sending the same id twice must not send twice",
  "restaurant_id": "delever restaurant id",
  "restaurant_name": "optional; the call must say it, sms templates use it",
  "purpose": "v1.2, optional: 'offer' (default) | 'interview' (call only: ask why the guest stopped ordering; no offer)",
  "campaign_id": "string",
  "variant": "experiment arm, e.g. 'A' | 'B' | 'control' (control is never sent)",
  "guest_ref": "pseudonymous guest id, never a phone number",
  "channel": "push | telegram | sms | call",
  "language": "uz_latn | uz_cyrl | ru",
  "message": "final text for push/telegram/sms; for call: the call goal in one sentence",
  "offer": {
    "promo_code": "unique per guest and channel, e.g. QYT-7F3K",
    "discount_pct": 15,
    "dish": "Plov chaykhana",
    "valid_from": "2026-12-19T15:00:00+05:00",
    "valid_to": "2026-12-19T17:00:00+05:00"
  },
  "send_at": "2026-12-19T14:30:00+05:00",
  "consent": {"sms": true, "call": false},
  "dry_run": true,
  "simulate": {"persona": "objection_then_yes", "now": "2026-12-19T11:00:00+05:00"}
}
```

- `offer` may be `null` (a "we miss you" message without a discount).
- `simulate` is optional and honored only when `dry_run` is true (scripted demos).
- v1.2 `simulate.now`: the clock for this one dry-run request. Every rule (quiet hours, frequency cap, offer expiry)
  is applied on it, so Refill can run a simulated campaign at any hour. Ignored for live sends.
- v1.2 interview simulation (call, dry-run only): `simulate = {"persona": "interview", "reason": "<reason code>",
  "detail": {"dish", "branch", "approx_date"}, "wants_callback": bool, "answer": "answers|no_answer|declined|opt_out"}`.
  Refill passes the simulator's hidden truth here, so the report can be checked against it.

### Interview calls (v1.2, `purpose: "interview"`)

Script: greeting, AI disclosure and recording notice -> "we noticed you haven't ordered from {restaurant} for a
while; could you tell us why?" -> listen -> one follow-up probe -> "may a manager contact you about this?" -> thanks
and goodbye. No discount, price, promo code or offer is ever mentioned (`offer` is ignored). Opt-out is honored at
once. Uzbek Latin, Uzbek Cyrillic and Russian. Same consent, 09:00-18:00 window and frequency rules as any call.

## Contact resolution (served by Refill core)

```
POST http://127.0.0.1:8700/internal/resolve_contact
body {"restaurant_id": "...", "guest_ref": "..."}
-> 200 {"phone": "+998..."}   or   404 (unknown guest)
```

- Localhost only. If `REFILL_INTERNAL_TOKEN` is set, send it as header `X-Refill-Token` (preferred) or `?token=`.
  Note: the query string shows up in uvicorn's access log.
- Channels set it as `SMS_CONTACT_RESOLVER_URL` / the call equivalent.
- In dry-run and tests, use a fake resolver with fake numbers (`+998 00 ...`, not a real operator code).
- The real resolver reads Delever MCP. The phone number is never stored or logged unmasked.

## Result

```json
{
  "request_id": "same id",
  "channel": "sms",
  "status": "blocked | queued | sent | delivered | failed | answered | no_answer | completed",
  "reason": "see the reason list below, or null",
  "cost_uzs": 0,
  "provider_ref": "provider message/call id or null",
  "outcome": "offer calls: 'interested' | 'not_interested' | 'callback' | 'opt_out' | null; interview calls: 'interviewed' | 'declined' | 'opt_out' | null",
  "purpose": "v1.2: echo of the request's purpose",
  "insight": "v1.2, interview calls: the object below, or null when no reason was heard",
  "events": [{"at": "ISO time", "status": "sent", "detail": "..."}],
  "dry_run": true
}
```

- **Dry-run results carry a simulated `cost_uzs`. Refill must not count any result with `dry_run: true` as spend.**
- Conversions (an order using `promo_code`) are matched by Refill core from Delever orders, not by the channel.

### Insight (v1.2, interview calls)

```json
{"reason": "late_delivery",
 "details": {"dish": "Osh", "branch": "Chilonzor", "approx_date": "2026-11-14", "note": "food arrived cold"},
 "sentiment": "negative",
 "summary": "one line for the manager, Uzbek Latin",
 "quote": "the guest's own words, <= 160 chars, phone numbers masked",
 "wants_callback": true,
 "language": "uz_latn",
 "source": "claude | keywords",
 "model": "claude-opus-5-5 | null",
 "confidence": 0.9}
```

Reason codes: `food_quality`, `wrong_or_missing_items`, `late_delivery` (incl. "arrived cold"), `courier_behaviour`,
`price`, `moved_or_away`, `switched_competitor` (another place or an aggregator), `ordering_problem` (app/site/phone),
`health_diet`, `other`. Any `details` value may be null. The full transcript stays in the call service; only the
insight (scrubbed) leaves it. Refill stores insights by `guest_ref` only.

### Results pushed to Refill (v1.2)

```
POST http://127.0.0.1:8700/internal/outreach_result
body: the Result + "guest_ref", "restaurant_id", "campaign_id"  (no transcript, no phone)
-> 200 {"ok": true, "stored": bool}
```

Localhost only; same `REFILL_INTERNAL_TOKEN` rule as the resolver (header `X-Refill-Token`). The call service posts
interview results from the voice demo and live calls when `CALL_RESULT_WEBHOOK_URL` is set (`CALL_REFILL_TOKEN` for the
token). Simulated dry-run calls are read from the `/send` response instead.

### Reason list

`control_group`, `no_consent`, `quiet_hours`, `frequency_cap`, `opted_out`, `offer_expired`, `invalid_request`,
`not_configured`, `no_contact`, `contact_error`, `provider_error`, `interrupted`.

## Rules every channel enforces in `check()`

1. `variant == "control"` -> blocked (`control_group`); `estimate_cost` returns 0.
2. SMS and call: `consent[channel]` must be true -> else blocked (`no_consent`).
3. SMS and call: within 09:00-18:00 Asia/Tashkent; 18:00:00 is already quiet. A call must fit entirely in the
   window (last start about 17:57). A queued SMS that would go out after 18:00 waits for 09:00 or is dropped
   (configurable) -> else blocked (`quiet_hours`).
4. Offer window already over -> blocked (`offer_expired`).
5. Frequency cap: at most 1 SMS and 1 call per guest per 7 days, per restaurant (configurable) -> blocked (`frequency_cap`).
6. Opt-out: permanent, per `guest_ref` across restaurants -> blocked (`opted_out`).

## Opt-out events

`POST /events {"event": "opt_out", "guest_ref" | "request_id": "...", "restaurant_id": "...", "channel": "sms"}`.
Each channel keeps its own list. Planned (not built yet): channels also post the event to Refill, and Refill forwards
it to the other channels when the guest asked to stop everything.

## Costs (config, not hard-coded)

Each channel reads unit prices from config and reports real cost per Result, so Refill can compute cost per
returned guest per channel. Researched starting values (to confirm with real contracts):

| Setting | Value | Source |
|---|---|---|
| `SMS_PRICE_UZS_PER_SEGMENT` | 175 (Uzmobile may be 350) | Eskiz advertising price, see `outreach_sms/NOTES.md` |
| `CALL_PRICE_UZS_PER_MIN` (call service, telephony only) | 250; about 225 via OnlinePBX, about 2,443 via Twilio | `outreach_call/NOTES.md` |
| `CALL_AI_PRICE_UZS_PER_MIN` (call service) | 350 (STT + TTS + LLM) | `outreach_call/config.py` |
| `REFILL_SMS_PRICE_UZS_PER_SEGMENT` / `REFILL_CALL_PRICE_UZS_PER_MIN` (Refill planning) | 175 / 600 all-in, `CALL_AVG_MIN` 1.5 | v1.2 alignment |

Cyrillic SMS often take 2 segments; the SMS service's `/estimate` is the source of truth (Refill's win-back funnel
calls `/estimate` per message and per call when the services run).
