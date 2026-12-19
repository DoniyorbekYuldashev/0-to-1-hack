# SMS channel: research, setup, open questions

Researched 2026-12-19 from public sources. Nothing was checked against a live Eskiz or PlayMobile account.

## What matters for the pitch

| Finding | Consequence |
|---|---|
| A new Eskiz sender name takes about a month and 300,000 UZS | Not possible during the hackathon |
| An Eskiz test account can send only 3 fixed texts | A custom SMS on stage needs an already-approved account (Delever or a pilot restaurant) |
| Replying "STOP" does not work with a named (one-way) sender | Opt-out needs a link, Telegram bot or phone: set `SMS_OPT_OUT_CONTACT` |
| Cyrillic costs about twice as much (70 characters per SMS) | Refill's budget math should use `/estimate` per guest, not one flat price |
| SMS ads need written or electronic consent | Delever must have an SMS consent flag per guest |

## Testing on our own phone (until a Delever or restaurant account exists)

Decided by Doniyor on 2026-12-19: production goes through Delever's or the restaurant's account; until then we
test ourselves. `SMS_PROVIDER=android` sends through [SMS Gateway for Android](https://docs.sms-gate.app/getting-started/local-server/)
in local server mode: `POST http://<phone>:8080/message`, Basic auth, `{"id", "textMessage": {"text"},
"phoneNumbers", "ttl"}`. Commands and setup are in the README.

- Plain HTTP only: connect the laptop to the phone's hotspot, not shared Wi-Fi.
- The docs do not give the success response or the local status path (`GET /message/{id}` is assumed), so
  the code does not depend on either to send.
- Tried against a mock only, not a real phone.
- A personal SIM is for testing, not for campaigns.

## Eskiz (notify.eskiz.uz)

Source: [official Postman collection](https://documenter.gw.postman.com/api/collections/663428/RzfmES4z?segregateAuth=true&versionTag=latest)
and the [iota-uz/eskiz](https://github.com/iota-uz/eskiz) client. `eskiz.uz` itself refused automated reading
(403), so its help-centre and price facts below come from search-result excerpts: **check them**.

| Topic | Facts |
|---|---|
| Auth | `POST /api/auth/login`, form `email`, `password` → `{"data": {"token"}}`. Token lives 30 days. `PATCH /api/auth/refresh`. Bearer on everything else |
| Single send | `POST /api/message/sms/send`, form `mobile_phone` (998XXXXXXXXX), `message`, `from`, `callback_url` (optional) → `{"id", "message", "status": "waiting"}` |
| Batch send | `POST /api/message/sms/send-batch`, JSON `{"messages": [{"user_sms_id" (≤12), "to", "text"}], "from", "dispatch_id", "callback_url"}` |
| Delivery callback | POST with `request_id` (Eskiz's id), `message_id`, `user_sms_id`, `phone_number`, `sms_count`, `status`, `status_date`. No signature |
| Statuses | `NEW, STORED, ACCEPTED, DELIVRD/DELIVERED, PARTDELIVERED, REJECTED/REJECTD, UNDELIV, EXPIRED, DELETED, UNKNOWN, ENROUTE` |
| Status query | `GET /api/message/sms/status_by_id/{id}`, `POST /api/message/sms/get-dispatch-status` |
| Sender name | `from`; `4546` is the default. List yours: `GET /api/nick/me`. [Help centre](https://eskiz.uz/knowledges/sms-service/frequently-asked-questions): apply in the cabinet, about a month, 300,000 UZS once, contracts only with Uzbek legal entities, operators confirm the name |
| Templates | `POST /api/user/template` (form `template`), `GET /api/user/templates`; states `moderation, inproccess, service, reklama, rejected`. That approval is mandatory before sending: **not confirmed officially** |
| Test mode | Only `Это тест от Eskiz`, `Bu Eskiz dan test`, `This is test from Eskiz` |
| Price (UZS per segment) | [SMS page](https://eskiz.uz/oz/sms): 95; advertising to Ucell, Uzmobile, Mobiuz 175. [Uzmobile from 2026-04-01](https://eskiz.uz/uz/news/smsuzmobile2026): service 145, advertising 350. Monthly fee: not found |

Default price in config is **175** (advertising). Uzmobile guests may cost 350: confirm in the contract.

## PlayMobile

Source: [SMS-Broker API spec (PDF)](https://playmobile.uz/wp-content/uploads/2022/08/http.pdf) and the
[integration page](https://playmobile.uz/instruction/).

| Topic | Facts |
|---|---|
| Auth | HTTP Basic. Base URL comes with the contract (not public) |
| Send (single and batch) | `POST <base>/send`, JSON: `{"messages": [{"recipient": "998…", "message-id" (≤20, unique), "sms": {"originator", "ttl", "content": {"text"}}}]}`. Also `priority`, `template-id`, `variables`, `timing` (`allowed-starttime/endtime`, `send-evenly`) |
| Response | 200 `Request is received`; 400 `{"error_code", "error_description"}` (100 server, 101 syntax, 102 account locked, 401 no originator, …) |
| Delivery callback | PlayMobile POSTs to `<your URL>/status`: `{"messages": [{"message-id", "channel", "status", "status-date", "description"}]}`. **Status values are not listed**; the code assumes `delivered` / `notdelivered`, `rejected`, `failed`, `expired` |
| Sender name | ≤11 characters, Latin, digits, some symbols, no Cyrillic. Approval process: not found |
| Templates, test mode, price | Not found |

The code sends `ttl` = seconds left until 18:00, so an undelivered message expires instead of arriving at night.
`timing.allowed-*` is not used: the spec's table and example disagree on the time format.

## Law: advertising SMS from 2026-11-01

Primary text: [PP-265 of 15.07.2026, clause 11](https://lex.uz/ru/docs/8329412).

| Rule | What the text says |
|---|---|
| Consent | SMS advertising only after the person's written or electronic consent. (The consent sentence names SMS, not calls) |
| Time | Advertising calls and notifications over mobile networks banned 18:00-09:00 |
| Registry | Companies providing advertising mailing services must first register their information system in the State register of personal-data databases |
| Blocking | Operators must block advertising calls and notifications on a subscriber's request |
| Liability | Counts as a breach of advertising and personal-data law; the resolution sets no fines |
| Opt-out text in the SMS | Not required by this resolution |

[Law "On advertising" ZRU-776](https://lex.uz/ru/docs/6052631) (partly read, via summary): Art. 30 requires prior
subscriber consent for advertising over telecom services; Art. 49 makes the advertiser liable for content and
the distributor for time, place and means; Art. 47 sets fines as multiples of the base calculation amount;
Art. 21 asks promotions to state their duration and organizer.

### Who must be the sender

Neither text read here names "restaurant or Delever". My reading, not legal advice:

- The **restaurant** is the advertiser: consent should name it, and every template starts with its name.
- Whoever **runs the mailing** (Delever, or the restaurant itself) carries the time rule and, as a service
  provider, the registry duty.
- **Not us as individuals**: Eskiz contracts only with legal entities. Use the provider account of Delever or of
  the restaurant; Refill only calls it.

## Setup checklist (Doniyor)

For the hackathon demo, nothing is needed: dry run works as is.

For real sends:

1. Ask Delever: whose SMS account is used per restaurant, and which sender name is approved there?
2. Get that account's API email and password (Eskiz) or base URL, login and password (PlayMobile).
3. `Copy-Item .env.example .env`, type the keys yourself.
4. Set `SMS_PROVIDER`, `SMS_SENDER`, `SMS_PRICE_UZS_PER_SEGMENT`.
5. Replace `SMS_OPT_OUT_CONTACT` with something a guest can really use.
6. Submit templates for moderation: `uv run refill-sms templates`.
7. Live contacts: Refill core serves the resolver, put its address in `SMS_CONTACT_RESOLVER_URL`.
8. Delivery callbacks: a public HTTPS address in `SMS_PUBLIC_BASE_URL` (Eskiz) or give PlayMobile
   `https://…/events/<secret>`; set `SMS_CALLBACK_SECRET` **and** `SMS_API_KEY` before exposing the port.
9. Check the mailing company is in the personal-data register.
10. Only then `SMS_DRY_RUN=false`, and test on your own number first.

## Proposals for `docs/` (coordinator)

1. **Contact resolver across projects**: Refill core serves `POST {restaurant_id, guest_ref}` → `{"phone": "+998…"}`
   (404 if unknown) on localhost; channels call it (`SMS_CONTACT_RESOLVER_URL`).
2. **Opt-out**: `POST /events {"event": "opt_out", "guest_ref" | "request_id", "restaurant_id"?}`. Here it is
   permanent and applies across restaurants (the cautious reading).
3. Add `offer_expired`, `invalid_request`, `no_contact` to the reason list (full list in README).
4. `message` must arrive as final text. Refill core can use `POST /render` to get it in the right language.
5. State that 18:00:00 is already quiet, and that `estimate` is 0 for `control`.

## Open questions

- Does Delever expose "send SMS" through its own API or MCP? Then a `DeleverProvider` would reuse the
  restaurant's account, sender name and templates, which is the shortest road to a real send.
- Are templates with a variable dish and discount accepted by moderation?
- Unverified assumption: the `request_id` in Eskiz's callback equals the `id` returned by send.
- Which price per operator does the actual contract give?
