# outreach_sms: the Refill SMS channel

Implements [`docs/outreach-contract.md`](../docs/outreach-contract.md) for `channel = "sms"`, port 8701.
Providers: Eskiz, PlayMobile, your own Android phone (testing), and a fake one for dry runs. **Dry run is the default; nothing has been sent to
a real provider yet** (both are tested against mocks only). Research and setup: [`NOTES.md`](NOTES.md).

## Run

From `outreach_sms/`:

```powershell
uv sync
```

Dry-run the sample batch. It prints each message with its segments and cost:

```powershell
uv run refill-sms dry-run samples/requests.json --now 2026-12-19T14:00:00+05:00
```

`--now` simulates the clock. Without it the real time is used, so outside 09:00-18:00 messages are blocked
or queued.

All templates in the three languages, with segments and cost:

```powershell
uv run refill-sms preview --restaurant "Demo Osh" --dish "Osh" --discount 15
```

Texts to submit for provider moderation:

```powershell
uv run refill-sms templates
```

HTTP service on `http://127.0.0.1:8701`:

```powershell
uv run refill-sms serve
```

Tests:

```powershell
uv run pytest -q
```

## Test on your own phone

Until a Delever or restaurant account exists, your Android phone can send the SMS from its own SIM
(your normal tariff applies). Testing only, not for campaigns.

1. On the phone, install [SMS Gateway for Android](https://github.com/capcom6/android-sms-gateway/releases)
   (APK from the project's releases) and allow it to send SMS.
2. Turn on the phone's **hotspot** and connect the laptop to it. The app's server is plain HTTP, so on shared
   Wi-Fi others could read its password and your messages.
3. In the app: switch **Local Server** on and tap **Start Service**. It shows an address, username and password.
4. Put them in `.env` yourself:

```
SMS_PROVIDER=android
ANDROID_SMS_URL=http://<address shown in the app>:8080
ANDROID_SMS_USER=<username>
ANDROID_SMS_PASSWORD=<password>
```

5. Send. It asks for the number and for a `yes` before sending:

```powershell
uv run refill-sms send-test
```

Add `--language ru` or `--language uz_cyrl`, or `--text "..."` for your own text.

`send-test` sends one real SMS even while `SMS_DRY_RUN=true`; leave that setting as it is. With
`SMS_PROVIDER=eskiz` it sends Eskiz's fixed test text instead.

## HTTP API

| Method and path | Body | Returns |
|---|---|---|
| `POST /estimate` | Request | `cost_uzs`, `segments`, `encoding`, `chars`, `non_gsm7`, normalized `message` |
| `POST /check` | Request | `{"allowed", "reason"}` |
| `POST /send` | Request | Result |
| `GET /status/{request_id}` | | Result (404 if unknown) |
| `POST /events` | provider callback, or `{"event": "opt_out", "guest_ref": "..."}` | `{"ok": true, ...}` |
| `POST /render` | `{language, restaurant_name, offer?, first_name?}` | same as `/estimate`, message built from a template |
| `GET /health` | | `dry_run`, `provider` |

`/render` is extra to the contract: Refill core can use it to fill the request's `message` field.

In-process use is the same four methods: `Channel().estimate_cost / check / send / status`. Queued messages go
out when `run_due()` is called; the service does that every 15 s.

## Rules

| Rule | Behaviour | `reason` |
|---|---|---|
| Control group | never sent, estimate is 0 | `control_group` |
| Consent | `consent.sms` must be exactly `true` | `no_consent` |
| Opt-out | permanent, across restaurants; cancels queued messages | `opted_out` |
| Window | `send_at` and the real send time in 09:00-18:00 Tashkent (18:00:00 is already blocked) | `quiet_hours` |
| Late queued message | `SMS_LATE_POLICY=defer` (next 09:00) or `drop` | `quiet_hours` |
| Offer already over at send time | not sent | `offer_expired` |
| Frequency cap | 1 SMS per guest per restaurant per 7 days, queued ones count | `frequency_cap` |
| Same `request_id` | returns the stored Result, sends once; a `failed` one is not retried, a `blocked` one is re-checked | |

Other reasons: `invalid_request`, `no_contact`, `contact_error`, `not_configured`, `provider_error`,
`delivery_failed`, `interrupted` (the process died mid-send; not retried), `unknown_request`.

- A real send needs **both** `SMS_DRY_RUN=false` in `.env` and `"dry_run": false` in the request.
- In a dry run, `cost_uzs` is what the send would cost, and the real resolver and provider are never called.
- A dry run does not use up a `request_id` or the live frequency cap.
- Contract v1.2: a dry-run request may carry `"simulate": {"now": "<ISO time>"}`, the clock for that request only
  (Refill's win-back funnel runs a simulated campaign at any hour; every rule is still applied on that clock). Ignored
  for live sends. `POST /check` also honors `"now"` in the body (v1.1).
- Phone numbers come from the resolver at send time, are not stored, and are logged as `+998 90 *** ** 67`.
- State (results, queue, opt-outs) is in `data/sms.sqlite3`. Deleting it resets caps **and forgets opt-outs**.

## Segments and cost

Cost = segments × `SMS_PRICE_UZS_PER_SEGMENT`.

| Text | One SMS | Per part when longer |
|---|---|---|
| GSM-7 (plain Latin) | 160 | 153 |
| UCS-2 (any Cyrillic, `ʻ`, `ʼ`, `’`, emoji) | 70 | 67 |

The channel turns Uzbek apostrophes into ASCII `'` (which is GSM-7), so Uzbek Latin usually stays at 1 segment.
`^ { } [ ] ~ \ | €` count as 2 characters in GSM-7.

## Settings

Copy `.env.example` to `.env` and type the keys in yourself.
