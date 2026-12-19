# outreach_call: notes, decisions, open questions

State on 2026-12-19 ~04:45 Tashkent. Facts from vendor pages were checked on 2026-12-19; `[U]` = not verified on an
official page. FX: 1 USD = 12,118.67 UZS (CBU, 19.12.2026).

## What works now

- Contract `Channel` (`CallChannel`) + FastAPI on :8702: `/estimate`, `/check`, `/send`, `/status/{id}`, `/events`.
  Dry run by default; dry-run `send()` simulates the call as a text dialog and returns the final Result.
- `check()` enforces control group, consent, 09:00-18:00 Tashkent (whole call must fit, so the last start is
  17:57), offer expiry, frequency cap (1 per guest per restaurant per 7 days), opt-out. Idempotent by
  `request_id`. Phone numbers only from the resolver at dial time, masked in logs/events, never stored.
- Script state machine in code (greet + AI disclosure + recording notice -> offer -> one objection -> confirm ->
  close), Uzbek Latin / Cyrillic and Russian. All facts come from `offer`; the LLM only classifies the reply and
  may add one fact-free sentence (digits and offer words are refused by a guard).
- Browser voice demo (`refill-call demo`), checked end to end in typed mode with Edge voices: full call, opt-out,
  result. Mic paths (server STT and browser STT) are written but **not yet tried with a real microphone** (the
  test browser has none): please try them on your laptop.
- 122 tests (`uv run pytest -q`): check() rules, idempotency, queue, opt-out, privacy, script transitions, keyword
  NLU table (uz Latin/Cyrillic, ru, missing apostrophes), LLM guard and fallbacks, WebSocket demo, STT adapter.

Not done: no carrier adapter (live `send()` returns `failed / not_configured`), no streaming STT, no barge-in.
The Claude NLU and the STT/TTS vendor adapters are written to their docs but **untested against the real APIs**:
there are no keys on this machine.

## Telephony: recommendation

| Option | Weekend? | Cost per min to +998 mobile | Audio to our Python | Blockers |
|---|---|---|---|---|
| **Browser call page (built)** | Yes, works now | 0 | WebSocket from the page | Not a real phone call |
| **OnlinePBX + Asterisk (pick for the pilot)** | No (contract) | "from 223.4 UZS" [U: mobile?] + plan 120,000 UZS/mo + number 42-50k UZS/mo | Asterisk 22.6+/23 on a Linux VPS: ARI originate + externalMedia over WebSocket (`chan_websocket`), 8 kHz u-law | Ask OnlinePBX sales whether an external SIP endpoint may register and dial out; Asterisk needs Linux (VPS/WSL/Docker) |
| Twilio Voice + Media Streams (fastest real phone) | 2-3 h if the card is accepted | $0.1972 + $0.0044 = **~2,443 UZS** | `<Connect><Stream>` WebSocket, 8 kHz u-law | Paid account only (trial blocks Media Streams); foreign caller ID -> low answer rate [U]; UZ cards [U] |
| Uzbek operator SIP trunk (Uztelecom, Beeline, Ucell...) | No (company contract, days-weeks) | unpublished; business mobile plans 84-105 UZS [U] | Same Asterisk path | Paperwork |
| Telnyx | No (KYC) | UZ termination not published | WebSocket | KYC, UZ number $50/mo |

Pick: **stage = browser page; pilot = OnlinePBX number + our own Asterisk bridged to `VoiceSession`**, because
Delever already integrates OnlinePBX/Asterisk, the caller ID is local +998, and it is ~10x cheaper than Twilio.
Twilio is the fallback if a real phone call must be shown before OnlinePBX is ready. I did not use Pipecat or
LiveKit: our pipeline is small, runs on Windows CPU, keeps the custom state machine and your STT, and talks the
same WebSocket-audio shape that Twilio and Asterisk use (`voice/audio.py` has the u-law codec). Pipecat
(BSD-2) is the choice later if we want streaming + barge-in quickly.

Adding a carrier = one class with `dial()` in `telephony.py` + a media WebSocket route that feeds
`VoiceSession` (decode u-law 8k -> 16k PCM, VAD, `on_audio`; send TTS as 8k u-law) + status posts to `/events`.

## STT and TTS: choice

| Role | Provider | Why | Price |
|---|---|---|---|
| STT primary | **Your Whisper fine-tune** (`UZ_STT_URL`, `tools/uz_stt_server.py`, faster-whisper float16 on the RTX 5080) | Best Uzbek, no per-minute cost | ~0 marginal |
| STT fallback 1 | ElevenLabs Scribe v2 (batch, `language_code=uzb`) | Uzbek supported, takes 8 kHz, one key for STT+TTS | $0.20/h (~40 UZS/min); realtime $0.22/h |
| STT fallback 2 | Azure Speech uz-UZ / ru-RU (short-audio REST) | Only vendor whose docs list real-time uz-UZ | ~$1/h [U] |
| TTS primary | **Azure** `uz-UZ-MadinaNeural` (or `SardorNeural`), `ru-RU-SvetlanaNeural` | Official Uzbek voices, low latency, 8 kHz u-law output for phones | ~$16 / 1M chars [U] |
| TTS fallback | ElevenLabs `eleven_v4_turbo` (Uzbek only on v3/v4 family; needs a voice id) | More natural | $0.04 / 1k chars |
| TTS demo only | Edge read-aloud (`edge-tts`, no key) | Works tonight with no account | free, unofficial, **not for production** |

Skipped: OpenAI (Uzbek not listed), Google TTS (no uz-UZ voice), AssemblyAI (no Uzbek streaming), MMS-TTS
(non-commercial licence). Deepgram Nova-3 `uz` ($200 free credit, no card) is a cheap extra STT fallback if you
want one; not wired.

## LLM

In the call (2026-12-19): `CALL_TURN_LLM_MODEL=claude-haiku-5-5`, thinking off, effort low, 2 s timeout, no
retries (Haiku has no server-side refusal fallback; a refusal or timeout falls back to keywords). Hybrid mode: clear
short replies ("ha", "yo'q", "keyinroq") and every opt-out are decided by the keyword matcher in ~1 ms; only longer
or unclear replies go to Claude. Interview calls never ask Claude between turns.

After the call: `CALL_LLM_MODEL=claude-opus-5-5`, structured JSON output, server-side refusal fallback
(`fallbacks="default"`, beta `server-side-fallback-2026-07-01`). Its quote, dish and branch are checked against the
transcript (`dialog/grounding.py`); failures are replaced or dropped and flagged `needs_check`.
Credentials: `ant auth login` (Console sign-in) or `ANTHROPIC_API_KEY` in `.env`.

## Latency per turn (measured on this laptop)

| Step | Measured | Notes |
|---|---|---|
| Keyword NLU | 0-6 ms | every turn |
| TTS Edge, uncached, first sentence | 1,373-1,879 ms (5 turns) | sentences synthesized in parallel, first one plays first |
| TTS Edge, uncached, whole line (bench) | 2.1-4.2 s uz; 9-22 s ru | Edge is slow and throttles; demo only |
| TTS from cache | 0-7 ms | script lines repeat; server warms demo lines at start (82/91 done) |
| Server turn, cached, typed reply | 1-14 ms | |
| Browser "heard after" (typed, cached) | 89-114 ms | end of reply -> first AI audio |
| Browser end-of-speech wait (VAD) | 450-900 ms per question | server sends `eos_ms` per state (2026-12-19) |
| Script + keyword NLU, 3 typed interview calls (`refill-call latency --run 3`) | p50 2 ms, p95 2 ms | cached Edge voice, 12 turns |
| Browser "heard after", typed interview, cached (2026-12-19) | p50 90 ms, p95 98 ms | 4 replies, uz_cyrl |
| STT (own / ElevenLabs / Azure) | **not measured** | no endpoint or keys here; run `refill-call bench` after filling `.env` |
| Claude NLU | **not measured** | no credentials here |

Expected with keys [estimate]: end-of-speech wait 0.45-0.9 s, of which STT now runs during the last part
(speculative STT at the first 250 ms pause) + own STT 0.2-0.4 s + TTS cached ~0 / Azure first sentence ~0.3-0.5 s
-> about 0.7-1.1 s mouth-to-ear for clear replies, less on the yes/no fast path; +0.5-1 s when Haiku is asked.

## Cost per talk minute (UZS)

| Part | Low | High |
|---|---|---|
| Telephony | OnlinePBX ~223 [U] | Twilio ~2,443 |
| STT | own model ~0 | ElevenLabs ~40-44 |
| TTS (~500 chars/min, repeated lines cached) | Azure ~97 [U] | ElevenLabs ~242 |
| LLM (~1.1k in + 0.2k out per Claude turn, ~1.5-2 Claude turns/min) | ~150 | ~200 |

Config defaults: `CALL_PRICE_UZS_PER_MIN=250`, `CALL_AI_PRICE_UZS_PER_MIN=350`, telephony rounded up per minute.
A 70 s answered call = 908 UZS (local trunk) or ~5,300 UZS with Twilio (`CALL_PRICE_UZS_PER_MIN=2450`).
Unanswered calls cost 0.

## What you set up yourself (nothing was bought or created)

1. `.env` from `.env.example`. For the stage: `AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION`; Claude via
   `ant auth login` or `ANTHROPIC_API_KEY`; optionally `ELEVENLABS_API_KEY` + voice ids.
2. GPU box: convert the fine-tune to CTranslate2, run `tools/uz_stt_server.py`, make it reachable from the laptop
   (LAN IP or a tunnel), set `UZ_STT_URL` and `UZ_STT_TOKEN`.
3. Pilot telephony: OnlinePBX account + +998 number + SIP credentials (ask whether an external Asterisk may
   register), a Linux VPS with Asterisk 22.6+/23 and a public IP. Or, for a quick real call: a paid Twilio
   account, a number, Uzbekistan enabled in Voice Geo Permissions, a public HTTPS/WSS URL.
4. Refill core: the contact resolver at `CALL_CONTACT_RESOLVER_URL` (same shape as the SMS channel's).

## Open questions for you

1. Does your Whisper fine-tune handle Russian and Uzbek-Russian mixing? If not, I route Russian calls to
   ElevenLabs/Azure STT first.
2. Female (Madina) or male (Sardor) Uzbek voice?
3. The greeting says "Suhbat yozib olinadi" / "Разговор записывается" (we keep text transcripts of dry runs; live
   transcripts only with `CALL_STORE_LIVE_TRANSCRIPTS=true`). Keep the notice, or not record live calls at all?
4. Model: settled 2026-12-19: Haiku 5.5 in the call, Opus 5.5 after the call (both are settings).
5. Which keys will you add before the checkpoint (14:00), so I can measure real STT/LLM latency with `refill-call bench`?

## Proposals for docs/ (coordinator decides)

- Request: optional `restaurant_name` (the call must say it; today it comes from `CALL_RESTAURANT_NAMES`).
- Call reasons beyond the contract list: `offer_expired`, `invalid_request`, `not_configured`, `no_contact`,
  `contact_error`, `provider_error`, `interrupted` (same names as the SMS channel).
- Dry-run Results carry the simulated cost in `cost_uzs` (as SMS does); Refill must not count dry runs as spend.
- Optional `simulate: {"persona": ...}` in a request, dry run only (for scripted demos).
- Extra endpoint `GET /calls/{request_id}/transcript`.
- Opt-out is per `guest_ref` across restaurants (as SMS); the frequency cap is per restaurant.

## Known limits

- Half duplex: the guest cannot interrupt the AI (no barge-in); the mic is ignored while the AI speaks.
- STT runs per utterance after a 750 ms pause (batch), not streaming.
- Keyword NLU covers common phrases only; unusual replies need Claude (or end as "unclear").
- Uzbek lines were written by me, not a native speaker: please read `dialog/texts.py` once.
