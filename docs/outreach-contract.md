# Outreach channel contract (v1.1)

Every channel (push, telegram, sms, call) exposes the same small interface, so Qayt's agent can pick a channel per
guest and the budget math can compare channels. Channels live in separate Python projects, so they exchange
**plain JSON-serializable dicts** (no shared imports). Field names below are exact.

v1.1 (early morning 2026-12-19) adds what the three builds agreed on: the contact resolver endpoint, `now` in `/check`,
optional request fields, the full reason list, opt-out events, and the dry-run cost rule.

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
and opt-out events). Ports: qayt 8700, sms 8701, call 8702.

- `POST /check` body: the request, plus optional `"now"` (ISO time) sent by Qayt so every service judges quiet
  hours on the same clock. Without `now`, the service uses its own clock.
- Extras are allowed and optional: sms `POST /render` (final text in the right language), call
  `GET /calls/{request_id}/transcript`.

## Request

```json
{
  "request_id": "uuid, idempotency key: sending the same id twice must not send twice",
  "restaurant_id": "delever restaurant id",
  "restaurant_name": "optional; the call must say it, sms templates use it",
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
  "simulate": {"persona": "objection_then_yes"}
}
```

- `offer` may be `null` (a "we miss you" message without a discount).
- `simulate` is optional and honored only when `dry_run` is true (scripted demos).

## Contact resolution (served by Qayt core)

```
POST http://127.0.0.1:8700/internal/resolve_contact
body {"restaurant_id": "...", "guest_ref": "..."}
-> 200 {"phone": "+998..."}   or   404 (unknown guest)
```

- Localhost only. If `QAYT_INTERNAL_TOKEN` is set, send it as header `X-Qayt-Token` (preferred) or `?token=`.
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
  "outcome": "for calls: 'interested' | 'not_interested' | 'callback' | 'opt_out' | null",
  "events": [{"at": "ISO time", "status": "sent", "detail": "..."}],
  "dry_run": true
}
```

- **Dry-run results carry a simulated `cost_uzs`. Qayt must not count any result with `dry_run: true` as spend.**
- Conversions (an order using `promo_code`) are matched by Qayt core from Delever orders, not by the channel.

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
Each channel keeps its own list. Planned (not built yet): channels also post the event to Qayt, and Qayt forwards
it to the other channels when the guest asked to stop everything.

## Costs (config, not hard-coded)

Each channel reads unit prices from config and reports real cost per Result, so Qayt can compute cost per
returned guest per channel. Researched starting values (to confirm with real contracts):

| Setting | Value | Source |
|---|---|---|
| `SMS_PRICE_UZS_PER_SEGMENT` | 175 (Uzmobile may be 350) | Eskiz advertising price, see `outreach_sms/NOTES.md` |
| `CALL_PRICE_UZS_PER_MIN` | about 225 via OnlinePBX; about 2,443 via Twilio | `outreach_call/NOTES.md` |

Cyrillic SMS often take 2 segments; the SMS service's `/estimate` is the source of truth. Qayt's planning defaults
(today 150 and 1,200) should be aligned to these at the morning merge.
