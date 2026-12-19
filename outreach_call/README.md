# outreach_call: Refill's AI call channel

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
uv run refill-call dry-run samples/request_uz.json --persona objection_then_yes
```

Other samples: `request_ru.json`, `request_cyrl.json`, `request_nooffer.json`, `request_interview.json`
(see [Interview calls](#interview-calls)). Personas: `interested`,
`objection_then_yes`, `question_then_yes`, `not_interested`, `two_objections`, `callback`, `opt_out`, `silent`,
`no_answer` (omit `--persona` for a pick based on `request_id`). Type the guest's replies yourself:

```powershell
uv run refill-call dry-run samples/request_uz.json --interactive --ignore-hours
```

**(b) Voice demo call in the browser** (the browser plays the guest's phone, no phone line):

```powershell
uv run --extra free-tts refill-call demo --ignore-hours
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
`data/tts_cache/` (the server warms the demo lines at start-up, and each call pre-renders its own lines when it
starts), then they play instantly.

**Reply latency.** The browser ends the guest's turn after a pause that depends on the question: 450 ms after a
yes/no question, 900 ms after "why?". At the guest's first 250 ms pause it already sends the audio so far, so STT
runs during the rest of that pause; if the guest stays quiet the turn ends without a second upload. A short, clear
"ha / yo'q / да / нет" ends the turn at once. With `CALL_DEMO_PHONE_AUDIO=true` (default) your voice is passed
through a phone line (300-3400 Hz, 8 kHz u-law) before STT, so accuracy and timing match a real call. Each AI bubble
shows "heard after N ms" (end of your speech -> AI voice playing); the call ends with a p50/p95 line, and every turn
goes to `data/latency.jsonl`:

```powershell
uv run refill-call latency
```

`--run 3` plays three typed calls through the real app and times every reply (`--tts silent` leaves the voice
provider out; `--no-llm` keeps Claude out of the loop).

Without any key the demo uses the keyword NLU and the free Edge voices (demo only). For the stage, add to `.env`:
`AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION` (official Uzbek/Russian voices), `ANTHROPIC_API_KEY` (or sign in with
`ant auth login`), and `UZ_STT_URL` (your Whisper server, below).

## The HTTP service

```powershell
uv run refill-call serve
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

Phone numbers come from `CALL_CONTACT_RESOLVER_URL` (Refill core; `POST {"restaurant_id", "guest_ref"}` ->
`{"phone"}`) at dial time and are never stored; logs and events show `+998 90 *** ** 67`. Dry runs use fake
numbers `+998 00 000 00 01`.

## Interview calls

A second call purpose: ask a guest who stopped ordering **why**, so the manager can fix the cause. Refill core sends
it after an SMS coupon did not bring the guest back (contract v1.2):

```json
{"purpose": "interview", "restaurant_name": "Lazzat", "offer": null, "...": "the usual request fields"}
```

- `purpose`: `"offer"` (default, unchanged) or `"interview"`. Anything else -> `invalid_request`.
- `restaurant_name`: the name the AI says, in both purposes (fallback `CALL_RESTAURANT_NAMES`).
- An interview ignores `offer` and never mentions a discount, price, promo code or offer.

The script: greeting (AI disclosure + recording, as in offer calls) -> "why did you stop ordering?" -> exactly one
follow-up (food -> which dish; delivery/courier -> when and which branch; price -> where do you order now;
switched -> what do you like more there; "everything was fine" -> the one thing you would change; other -> tell me
more) -> "may a manager contact you?" -> goodbye. The "why?" question invites criticism. An opt-out at any point
ends the call and is saved at once; "no"/"busy" at the greeting -> `declined`; refusing to say why skips the
follow-up; two silences end the call. "Are you a robot?" and "how much is it?" get a fixed answer (yes, an AI; a
manager will tell the price) and the question again, at most twice. "Let me talk to a person" promises the
manager's callback, asks once more why (for the manager), and does not ask about the callback again. Every
interview turn uses the keyword NLU (no Claude in the loop), in all three languages.

Outcomes: `interviewed`, `declined`, `opt_out`, or `null` (no answer, or no reason heard). Every Result now has
`"purpose"`; an interview Result also has `"insight"` (null when no reason was heard), and `GET /status` returns it:

```json
{"reason": "late_delivery",
 "details": {"dish": "Osh", "branch": "Chilonzor", "approx_date": "2026-11", "note": "food arrived cold"},
 "sentiment": "negative", "summary": "Mehmon yetkazib berish kechikkani uchun ...",
 "quote": "Osh sovib qolgan edi ...", "wants_callback": true, "language": "uz_latn",
 "source": "keywords", "model": null, "confidence": 0.75}
```

`reason` is one of `food_quality`, `wrong_or_missing_items`, `late_delivery` (cold food counts here),
`courier_behaviour`, `price`, `moved_or_away`, `switched_competitor`, `ordering_problem`, `health_diet`, `other`.
`approx_date` is `YYYY-MM-DD` or `YYYY-MM`; `note` is English, `summary` Uzbek Latin; `quote` (at most 160
characters) has phone numbers masked. The transcript stays in this service.

**Grounding** (`dialog/grounding.py`): nothing in an insight is kept unless the code can point to where it came
from. Every fragment of the `quote` must occur word for word in what the guest said (case, apostrophes, script and
punctuation normalised); a quote that fails is replaced by the keyword quote and the insight is flagged. A dish or
branch the guest never mentioned is dropped. Extra fields: `quote_verified`, `evidence_lines` (transcript indexes),
`keyword_reason` (what the keyword extractor found), `checks` (e.g. `quote_not_in_transcript`,
`reason_differs_from_keywords`, `dish_not_said`) and `needs_check` (a person should read this one).

**Models.** In the call, unclear offer-call turns go to `CALL_TURN_LLM_MODEL` (default `claude-haiku-5-5`,
thinking off, effort `CALL_TURN_LLM_EFFORT=low`, `CALL_TURN_LLM_TIMEOUT_SEC=2`, no retries: on timeout the keyword
answer is used). After the call, the insight comes from `CALL_LLM_MODEL` (default `claude-opus-5-5`).

**Who extracts the insight** (`CALL_INSIGHT_LLM`): `hybrid` (default) uses Claude (`CALL_LLM_MODEL`, structured
output with the reason list as an enum) for voice-demo and live calls when credentials exist, and keywords for
simulated dry runs; `always` uses Claude for every call; `off` keywords only. Phone numbers are masked before the
transcript is sent; any failure (no credentials, timeout, refusal, bad output) falls back to keywords. Server-side
refusal fallbacks are on (`fallbacks: "default"`). Credentials: `ant auth login`, or `ANTHROPIC_API_KEY` in `.env`.

**Push to Refill**: with `CALL_RESULT_WEBHOOK_URL` set, every finished voice-demo or live interview is POSTed there
(the Result plus `guest_ref`, `restaurant_id`, `campaign_id`; no transcript), with header `X-Refill-Token` when
`CALL_REFILL_TOKEN` is set. It runs in the background with a 3 s timeout and never fails the call. Simulated dry
runs are not pushed (Refill reads their Result from `/send`).

**Dry-run extras** (`simulate`, dry runs only):

| Field | Meaning |
|---|---|
| `"now": "2026-12-19T11:00:00+05:00"` | simulated clock for this request (rules, scheduling, events). A later `send_at` is fast-forwarded and completed at once |
| `"persona": "interview"` | the simulated interview guest |
| `"reason"` | the guest's reason (default: picked from `request_id`) |
| `"detail": {"dish", "branch", "approx_date"}` | what the guest says when asked |
| `"wants_callback"` | the guest's answer to the callback question |
| `"answer"` | `answers` / `no_answer` / `declined` / `opt_out` (default about 80/15/3/2 %, from `request_id`) |

Try it:

```powershell
uv run refill-call dry-run samples/request_interview.json --persona interview --reason late_delivery
```

`--answer declined` (or `no_answer`, `opt_out`) changes how the guest answers. In the browser demo
(`uv run --extra free-tts refill-call demo --ignore-hours`) pick **Interview: why did you leave?**, any of the
three languages, and answer as the guest; after the goodbye an insight card (reason, summary, quote, callback,
source) appears under the transcript.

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

## Check providers, quality and tests

```powershell
uv run refill-call bench --sample uz
```

Simulated guests with a hidden truth card (reason x language x wording, plus robot / price / person questions,
opt-outs, refusals), scored with pass/fail gates: reason accuracy >= 85 %, callback >= 95 %, completion >= 95 %,
and 100 % for opt-outs honoured, agent lines from templates only, no offer words, quotes found in the transcript.
`--claude` lets a Claude model (`--model`, default Haiku 5.5) play the guests instead; it costs a little.

```powershell
uv run refill-call simsuite
```

Speech through a phone line and noise into your STT: word error rate per language, STT p50/p95, and whether the
reason survives. Your own recordings are the honest test (`--wav-dir`: `uz_01.wav` + `uz_01.txt`, ...); without
them the configured TTS reads the simulated guests' answers. Needs an STT provider in `.env`.

```powershell
uv run refill-call werbench --wav-dir D:\recordings\guests --snr 15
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
  dialog/llm.py     Claude NLU (claude-haiku-5-5 by default, structured output) + guard against invented facts
  dialog/interview.py      interview script (greet -> why -> one probe -> callback -> close)
  dialog/interview_sim.py  simulated interview guest (reason x language phrase bank)
  dialog/insight.py        keyword insight: reason, dish, branch, date, summary, quote
  dialog/insight_llm.py    Claude insight extractor + CALL_INSIGHT_LLM modes
  dialog/grounding.py      quote / dish / branch checks against the transcript, needs_check flag
  simsuite.py       simulated-caller suite and gates (refill-call simsuite)
  werbench.py       audio-loop STT accuracy bench (refill-call werbench)
  latency.py        reply-latency log summary and typed-call timing (refill-call latency)
  webhook.py        pushes finished interview Results to Refill core
  voice/            STT chain (own Whisper, ElevenLabs, Azure), TTS chain (Azure, ElevenLabs, Edge), browser session
  telephony.py      carrier interface (none wired yet)
  web/              demo page
tools/uz_stt_server.py   reference STT server for the GPU box
```
