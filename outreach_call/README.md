# outreach_call: Qayt's AI call channel

Outbound AI phone calls in Uzbek (Latin / Cyrillic) and Russian, for high-value guests at risk who consented to
calls. It implements `docs/outreach-contract.md` (channel `"call"`): a `Channel` class and a FastAPI service on
port 8702. Everything is a **dry run by default**: no phone is dialed until `CALL_DRY_RUN=false` and a telephony
provider is configured (none is wired yet; see `NOTES.md`).

A call: 09:00-18:00 Tashkent only, the assistant says it is an AI calling for the restaurant and that the call is
recorded, makes the personal offer from the request (dish, discount, time window, promo code), handles one
objection, confirms, and records `interested` / `not_interested` / `callback` / `opt_out`. An opt-out is saved
the moment it is heard and blocks every later call to that guest.

## Run it

Windows PowerShell, from this folder (`uv` installs Python 3.12 deps on first run).

```powershell
uv sync --extra free-tts
```

**(a) Dry-run text call from a sample request** (simulated guest; nothing is dialed, no keys needed):

```powershell
uv run qayt-call dry-run samples/request_uz.json --persona objection_then_yes
```

Other samples: `request_ru.json`, `request_cyrl.json`, `request_nooffer.json`. Personas: `interested`,
`objection_then_yes`, `question_then_yes`, `not_interested`, `two_objections`, `callback`, `opt_out`, `silent`,
`no_answer` (omit `--persona` for a pick based on `request_id`). Type the guest's replies yourself:

```powershell
uv run qayt-call dry-run samples/request_uz.json --interactive --ignore-hours
```

**(b) Voice demo call in the browser** (the browser plays the guest's phone, no phone line):

```powershell
uv run --extra free-tts qayt-call demo --ignore-hours
```

It opens <http://localhost:8702/demo>. Press **Call me**, listen, and answer like the guest. Under "Guest speaks
via" pick:

- **Mic → server STT**: your speech goes to the STT chain (`UZ_STT_URL` = your own Whisper, then ElevenLabs,
  then Azure). Needs at least one of them in `.env`.
- **Mic → browser speech recognition**: Chrome/Edge recognize the speech (`uz-UZ` / `ru-RU`); no key needed.
- **Keyboard only**: type the guest's replies (stage backup).

`--ignore-hours` (the "Rehearsal" box) only lets the demo run outside 09:00-18:00 and is written into the call's
events; the contract API never ignores the window. Each bubble shows what the AI understood (intent, NLU source)
and the latency of each step. The first run of each line is slower: script lines are synthesized once into
`data/tts_cache/` (the server warms the demo lines at start-up), then they play instantly.

Without any key the demo uses the keyword NLU and the free Edge voices (demo only). For the stage, add to `.env`:
`AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION` (official Uzbek/Russian voices), `ANTHROPIC_API_KEY` (or sign in with
`ant auth login`), and `UZ_STT_URL` (your Whisper server, below).

## The HTTP service

```powershell
uv run qayt-call serve
```

| Endpoint | What it does |
|---|---|
| `POST /estimate` | Request -> `{"cost_uzs", ...}`: one answered call of `CALL_EXPECTED_SECONDS` |
| `POST /check` | Request -> `{"allowed", "reason"}`; optional `?now=ISO` |
| `POST /send` | Request -> Result. Idempotent by `request_id`; future `send_at` is queued |
| `GET /status/{request_id}` | Latest Result (404 if unknown) |
| `POST /events` (`/events/{secret}`) | Opt-out `{"event": "opt_out", "guest_ref" or "request_id"}` or a carrier status `{"provider_ref", "status", "outcome", "duration_sec"}` |
| `GET /calls/{request_id}/transcript` | The dialog (dry runs and demo; live only if `CALL_STORE_LIVE_TRANSCRIPTS=true`) |
| `POST /opt_out` | Manual opt-out `{"guest_ref"}` |
| `GET /demo`, `WS /demo/ws` | Browser voice demo |

`CALL_API_KEY` set -> every contract endpoint needs `Authorization: Bearer <key>`. `CALL_CALLBACK_SECRET` set ->
carriers post to `/events/<secret>`.

`check()` blocks, in this order: `control_group`, `invalid_request` (missing ids, a phone number as `guest_ref`,
wrong channel or language), `no_consent` (`consent.call` must be `true`), `opted_out`, `quiet_hours` (`send_at`
and the actual call time must fit 09:00-18:00 including `CALL_MAX_SECONDS`, so no call starts after 17:57),
`offer_expired`, `frequency_cap` (1 call per guest per restaurant per 7 days, unanswered calls included).
Dry-run calls and opt-outs heard in simulated calls never block real calls.

Phone numbers come from `CALL_CONTACT_RESOLVER_URL` (Qayt core; `POST {"restaurant_id", "guest_ref"}` ->
`{"phone"}`) at dial time and are never stored; logs and events show `+998 90 *** ** 67`. Dry runs use fake
numbers `+998 00 000 00 01`.

## Your own STT model on the GPU server

`tools/uz_stt_server.py` is a small server for your Whisper fine-tune (CTranslate2 + faster-whisper). On the GPU
box, convert once, then run it:

```powershell
ct2-transformers-converter --model D:\models\my_rubaistt_ft --output_dir D:\models\my_rubaistt_ct2 --quantization float16 --copy_files tokenizer.json preprocessor_config.json
```

```powershell
$env:UZ_STT_MODEL_PATH="D:\models\my_rubaistt_ct2"; $env:UZ_STT_TOKEN="choose-a-secret"; uv run tools/uz_stt_server.py --port 9000
```

Then in this folder's `.env`: `UZ_STT_URL=http://<gpu-box>:9000/transcribe` and the same `UZ_STT_TOKEN`. It runs
with `language=uz`, VAD on, `condition_on_previous_text=False`, greedy decoding. If the endpoint is down the chain
falls back to ElevenLabs Scribe, then Azure. `UZ_STT_MODEL_PATH` in this folder's `.env` loads the same model
in-process instead (`uv sync --extra local-stt`; CPU int8, slow).

## Check providers and tests

```powershell
uv run qayt-call bench --sample uz
```

```powershell
uv run pytest -q
```

## Layout

```
src/outreach_call/
  channel.py        Channel (contract): estimate_cost, check, send, status, opt-out, events, dry-run simulation
  api.py            FastAPI on :8702 + /demo
  dialog/script.py  call script state machine (greet -> offer -> one objection -> confirm -> close)
  dialog/texts.py   fixed Uzbek/Russian lines; every fact comes from the request's offer
  dialog/nlu.py     keyword NLU (uz Latin/Cyrillic + ru), opt-out source of truth
  dialog/llm.py     Claude NLU (claude-opus-5-5, structured output) + guard against invented facts
  voice/            STT chain (own Whisper, ElevenLabs, Azure), TTS chain (Azure, ElevenLabs, Edge), browser session
  telephony.py      carrier interface (none wired yet)
  web/              demo page
tools/uz_stt_server.py   reference STT server for the GPU box
```
