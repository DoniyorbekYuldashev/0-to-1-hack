# Refill interview call agent: research and build plan

19 December 2026, Tashkent · research only, no code changed · "est." = my estimate · [U] = not checked on a primary
page · full sourced notes: `side-session-notes/.../research_notes/call-agent/` (models.md, harness.md,
craft-analytics-tests.md)

## 0. Checkpoint block (say this at 14:00)

1. **The funnel runs end to end today:** 3,370 lapsed guests → SMS coupon vs a control group (+12.3 points) → an AI
   interview call to the guests the coupon did not bring back → a "why guests left" report for the manager.
2. **The call agent cannot make things up:** every sentence it says is a pre-written Uzbek/Russian line filled only
   from known data; the AI only picks the next step from a closed list and turns the answer into a fixed reason.
3. **Next, by tomorrow 10:00:** a natural phone conversation at about 1 second per reply: my own Uzbek Whisper model
   on GPU, every line pre-rendered, and end-of-turn timing tuned per question. Speech-to-speech models don't support
   Uzbek and can't be kept on script, so we don't use them.
4. **Also by tomorrow, calls become problems to tackle:** each reason is backed by the guest's exact quote, counted with an
   uncertainty range and ranked by so'm lost, e.g. "late delivery, Chilonzor: N guests, X so'm a month at risk".
5. **Then the loop closes:** the manager marks a problem fixed → Refill tells exactly those guests "we fixed it" with
   an offer → measures who returns against a control group.

## 1. Recommended stack

| Part | Recommended | Fallback | Why |
|---|---|---|---|
| STT | **Own Whisper fine-tune on the RTX 5080**, one batch call per utterance (not streaming), started speculatively at the first pause | **ElevenLabs Scribe v2 Realtime / v3 Live** (cloud); if the GPU is down and no network: NVIDIA FastConformer uz (115M, CTC, CPU) | Own model: best fit for Uzbek, ~0 marginal cost, ~0.15-0.35 s per short clip (est.). Scribe: $0.22/h, ~150 ms, handles mid-sentence Uzbek-Russian switching |
| TTS | **Azure**, every fixed line **pre-rendered** as 8 kHz µ-law files; live Azure only for slots (name) | ElevenLabs v4 Turbo (~100 ms, `ulaw_8000`) or Yandex (3 Uzbek voices) | Official Uzbek voices, native 8 kHz µ-law, $15 / 1M chars with 0.5M free a month; pre-rendering makes TTS latency ~0 |
| LLM | Keywords + **Haiku 5.5** for unclear turns; **Opus 5.5** after the call | Keywords only | see the LLM table below |
| End of turn | Per-question silence + short-answer fast path; Smart Turn v3 on Russian | Fixed 750 ms (today) | no model covers Uzbek (section 2) |
| Transport | Browser demo now (mic downsampled to 8 kHz µ-law to sound like a phone); Asterisk `chan_websocket` + OnlinePBX later | Twilio Media Streams (~2,443 so'm/min) | local +998 caller ID, ~10x cheaper than Twilio (`outreach_call/NOTES.md`) |

Cost of one answered 75 s call (est.): OnlinePBX ~280-450 so'm [U] (per-minute rounding) + own STT 0 + cached TTS
~20 + Haiku turns ~10 + Opus extraction ~270 ≈ **600-750 so'm** (with Twilio ≈ 3,000-5,000). Close to Refill's
planning price of 600 so'm/min all-in.

### STT on 8 kHz phone audio (Uzbek + Russian)

| Vendor | Streaming | uz / ru | Published Uzbek WER (read speech) | $/h | uz-ru switching | Verdict |
|---|---|---|---|---|---|---|
| **Own Whisper fine-tune** | batch per utterance | uz / ? | not benchmarked yet | ~0 | ? (test) | **primary** |
| ElevenLabs Scribe v2 RT / v3 Live | WebSocket, ~150 ms | yes / yes | 11.6 FLEURS, 13.8 CV ([Tembra](https://huggingface.co/TembraAIPlatform/tembra-asr-low-resource), vendor-authored) [U]; ElevenLabs rates its Uzbek "Good" (10-20%) | 0.22 | yes (v3 Live multilingual) | **fallback** ([docs](https://elevenlabs.io/docs/overview/capabilities/speech-to-text), [pricing](https://elevenlabs.io/pricing/api)) |
| Google Chirp 3 | gRPC | uz-UZ Preview (EU) / yes | 7.6 FLEURS, 10.0 CV (Tembra) [U] | 0.96 | not confirmed in streaming | test ([docs](https://docs.cloud.google.com/speech-to-text/docs/models/chirp-3)) |
| Yandex SpeechKit v3 | gRPC | yes / yes | none | ~0.32 (15 s units) | restrict to [ru-RU, uz-UZ]; may misdetect inside a sentence | Russian-heavy calls ([models](https://aistudio.yandex.ru/docs/en/speechkit/stt/models), [pricing](https://aistudio.yandex.ru/docs/en/speechkit/pricing)) |
| Azure | yes | yes / yes | none | 1.00 | unclear | expensive ([pricing](https://azure.microsoft.com/pricing/details/speech/)) |
| Deepgram Nova-3 | WebSocket | yes / yes | none | 0.29 (promo) | **no** (Uzbek monolingual) | skip ([languages](https://developers.deepgram.com/docs/models-languages-overview)) |
| Soniox / Gladia | WebSocket | yes / yes | none | ~0.12 / 0.75 [U] | Gladia claims mid-sentence uz+ru | test on 50 real calls ([Soniox](https://docs.soniox.com/stt/concepts/supported-languages), [Gladia](https://docs.gladia.io/chapters/language/code-switching.md)) |
| Speechmatics · Gemini Live · OpenAI | – | no Uzbek / Uzbek not listed / `gpt-4o-transcribe` and `whisper-1` shut down 2027-02-26 | – | – | – | skip ([Speechmatics](https://docs.speechmatics.com/introduction/supported-languages), [OpenAI](https://developers.openai.com/api/docs/guides/speech-to-text)) |
| Local: Muxlisa · Aisha · Kotib · UzbekVoice | Muxlisa ? · Aisha REST only · Kotib open model · UzbekVoice no public API | uz | Muxlisa 11.39% on call-centre audio, unnamed benchmark [U] | no public prices | ? | ask sales ([Muxlisa](https://uzinfocom.uz/en/news/522), [Aisha](https://aisha.group/en/tts-uzbek)) |

What this means for your model:
- **Base Whisper large-v3 scores ~90% WER on Uzbek FLEURS** (Tembra), so the fine-tune is essential; published
  Whisper fine-tunes reach 25.6 FLEURS ([BuzzASR](https://huggingface.co/BuzzASR/uzbek), own numbers), while
  CTC/RNN-T models do better on the same sets: GigaAM v2 7.0 on 200 FLEURS clips
  ([uz-asr-bench](https://github.com/xakoch/uz-asr-bench)), NVIDIA FastConformer uz 16.5% on CV17
  ([HF](https://huggingface.co/nvidia/stt_uz_fastconformer_hybrid_large_pc)), Clarion 8.1% on spontaneous speech
  ([Clarion](https://www.clarion.uz/en/benchmark), own benchmark). Benchmark the fine-tune with the same
  normalisation (lowercase, Cyrillic→Latin, one apostrophe) and report CER too.
- **Phone audio:** no published 8 kHz Uzbek Whisper results. Expect 2-3x worse WER on conversational phone audio
  than on read speech (est.). Fix in training: resample to 8 kHz and back, G.711 µ-law, packet-loss gaps, phone noise.
- **Do not stream Whisper:** `whisper_streaming` averages 3.3 s latency ([paper](https://arxiv.org/html/2307.14743));
  SimulStreaming needs plain PyTorch and ≥ 10 GB VRAM ([repo](https://github.com/ufal/SimulStreaming)). Whisper pads
  every call to 30 s, so a 1-4 s clip costs ~0.15-0.35 s on the 5080 (large-v3 fp16; turbo ~0.1-0.2 s), but ~3-10 s
  on CPU int8 (est.): CPU is not a real-time fallback.
- **Code-switching** is the open risk: test 5-10 mixed recordings on the fine-tune and on Scribe v3 Live.

### TTS (Uzbek + Russian)

| Vendor | Uzbek voices | Russian | 8 kHz µ-law out | First audio | Price / 1M chars | Verdict |
|---|---|---|---|---|---|---|
| **Azure** | Madina, Sardor (no custom phonemes) | Svetlana, Dmitry, HD voices | yes | 100-300 ms (est.) | $15, 0.5M free/month | **primary** ([voices](https://learn.microsoft.com/azure/ai-services/speech-service/language-support?tabs=tts), [pricing](https://azure.microsoft.com/pricing/details/speech/)) |
| ElevenLabs | v3, v4 ($80), v3 Conversational / **v4 Turbo** ($40, ~100 ms); not Flash v2.5 / Multilingual v2 | all | yes (`ulaw_8000`) | ~100-165 ms model latency | $40-80 | fallback if it wins the A/B ([models](https://elevenlabs.io/docs/overview/models)) |
| Yandex SpeechKit | nigora, zamira, yulduz | many | ? | ? | ~$5.33 | cheap alternative ([voices](https://aistudio.yandex.ru/docs/en/speechkit/tts/voices.html)) |
| Google Cloud TTS | **none** | yes | – | – | – | skip ([voices](https://docs.cloud.google.com/text-to-speech/docs/voices)) |
| Aisha (local) | yes | ? | ? | ? | free tier | include in the A/B |

No published naturalness (MOS) score exists for any Uzbek voice: a 5-listener A/B on 10 prompts (Azure Madina vs
Yandex Zamira vs ElevenLabs v4 Turbo vs Aisha) takes ~30 min (est.) and decides it.

### Speech-to-speech realtime models: no

| Model | Uzbek | Price (est.) | Source |
|---|---|---|---|
| OpenAI gpt-realtime-2 | not listed | $32 / $64 per 1M audio tokens ≈ $0.10/min (est.) | [OpenAI](https://developers.openai.com/api/docs/models/gpt-realtime) |
| Gemini Live (native audio) | not supported | ~$3 / $12 per 1M | [limits](https://firebase.google.com/docs/ai-logic/live-api/limits-and-specs), [pricing](https://ai.google.dev/gemini-api/docs/pricing) |

For: one hop, lowest latency, natural prosody, built-in interruptions. Against (decisive): no or weak Uzbek; the
model speaks freely, so it can paraphrase questions or promise things (breaks layer 1 of section 3); your own
STT cannot be used; harder to audit; fast model churn. Revisit when one lists Uzbek and offers a strict
"say exactly this text" mode.

### LLM: per turn vs after the call

Prices: Anthropic first-party, per 1M tokens (input / output), from the `claude-api` skill (cached 2026-11-03):
Haiku 5.5 $0.10 / $0.50 (prompts ≤ 100k), Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20. FX 12,118.67 so'm/USD.

| Job | Model | Settings | Why | Cost (est.) |
|---|---|---|---|---|
| In-call turn understanding | **Keywords first** (0-6 ms, measured), then **Haiku 5.5** only for unclear replies | `thinking: disabled` at effort `low`, structured output with an enum per state, 700 ms timeout, an acknowledgement clip plays meanwhile | Smallest, fastest model; the job is a closed classification. Opus 5.5 cannot turn thinking off (every effort level 400s), so it is the wrong tool on the critical path. Haiku 5.5 has no server-side refusal fallback: on refusal or timeout, use the keyword result | ~1.5k in + 50 out ≈ **2 so'm a turn** |
| After-call extraction (reason, details, quote) | **Opus 5.5** (as today) | effort `low`, structured output, server-side fallbacks on | Quality matters, latency does not (runs after hang-up); Uzbek/Russian mixed text | ~2.5k in + 0.6k out ≈ **270 so'm a call**; Sonnet 5.5 ≈ 135 so'm if needed |
| Weekly theme discovery over all calls | **Opus 5.5** via Message Batches (50% off) | summarise → cluster → label (Clio pattern) | Few calls a week, quality first | < 1,000 so'm a week (est.) |
| Simulated guests in tests | Sonnet 5.5 (or Haiku 5.5 for volume) | personas with a hidden truth card | Needs to role-play mixed Uzbek-Russian well | ~1 so'm a turn (Haiku) |

Measure TTFT for Haiku 5.5 from Tashkent before relying on it: no published figure was found. Prompt caching helps
only above the model's minimum cacheable prefix (512-4,096 tokens by model), so keep the in-call prompt short instead.

## 2. Harness and latency

### Budget per turn (phone path, target ≤ 1 s from end of the guest's speech to first agent audio)

| Step | Now | Target | How |
|---|---|---|---|
| Phone network + jitter buffer in | – (browser) | 60-150 ms est. | Asterisk/Twilio, nothing to do |
| End-of-speech wait | 750 ms fixed | **300-450 ms** on yes/no questions, 600-900 ms on the open "why" | per-question timeout + fast path (below) |
| STT final | batch after the wait | 100-350 ms est. on the RTX 5080 (turbo vs large-v3) | start STT at the first 300 ms pause (speculative); at the timeout the text is ready; discard it if the guest keeps talking |
| Understanding | keywords 0-6 ms | same; Haiku only for unclear turns | ack clip ("Tushunarli" / "Понятно") covers the Haiku call |
| TTS | 0-7 ms cached; 1.4-1.9 s uncached (Edge) | 0-10 ms | pre-render every branch line for this restaurant when the call is dialled |
| Playout | – | 60-150 ms est. | |
| **Total** | ~0.85 s + STT in the browser | **~0.6-1.1 s est.** | |

Published reference points: Twilio's target is 1,115 ms mouth-to-ear, 1,400 ms upper limit
([Twilio](https://www.twilio.com/en-us/blog/developers/best-practices/guide-core-latency-ai-voice-agents)); the
Pipecat primer budgets ~1.3 s and targets 1.5 s ([voiceaiandvoiceagents.com](https://voiceaiandvoiceagents.com/));
a listener-side study measured medians of 2.6 s (Pipecat) and 3.1 s (LiveKit) and found frameworks under-report their
own latency by 9-22% ([arXiv 2611.19118](https://arxiv.org/abs/2611.19118)). Humans answer in ~200 ms on average
([Stivers et al. 2009](https://pmc.ncbi.nlm.nih.gov/articles/PMC2705608)). Our script design (cached lines, no LLM on
the critical path) is why ≤ 1 s is realistic where generic LLM agents are not.

### Decisions

| Topic | Decision | Reason |
|---|---|---|
| Framework (hackathon) | **Keep our own pipeline** | It works on Windows, keeps the state machine and your STT; a port is 12-20 h (Pipecat) or 20-35 h + a server (LiveKit), est. |
| Framework (production) | **Pipecat** (BSD-2), our state machine as a custom processor | Python, official Twilio/Telnyx/Plivo/Exotel/Vonage serializers, community `pipecat-asterisk`, built-in interruptions, idle and voicemail handling ([docs](https://docs.pipecat.ai/api-reference/server/services/serializers/asterisk.md)). LiveKit only if we want its SIP/WebRTC infra; its turn models cover neither Uzbek nor Russian ([LiveKit](https://docs.livekit.io/agents/logic/turns/turn-detector.md)) |
| SIP / OnlinePBX | Asterisk 22.6+ `chan_websocket` on Linux (VPS/WSL/Docker), 8 kHz µ-law ↔ our `VoiceSession` | Same WebSocket-audio shape as Twilio; open question: may an external SIP endpoint register on OnlinePBX ([Asterisk docs](https://docs.asterisk.org/Configuration/Channel-Drivers/WebSocket)) |
| End of turn | Per-question silence timeout; **fast path 250-300 ms** when the whole reply is "ha / yo'q / да / нет"; **+500 ms** if the reply ends on "lekin, chunki, va, ну, потому что"; **Smart Turn v3** on Russian turns | No published end-of-turn model supports Uzbek; Smart Turn v3 does Russian at 93.7% accuracy, 12-95 ms on CPU, BSD-2, and Turkish at 97.1% (test it on 20-30 Uzbek clips) ([smart-turn](https://github.com/pipecat-ai/smart-turn)) |
| Barge-in | Phone: **keep half duplex** this weekend. Browser demo: optional barge-in with `echoCancellation`, stop playback after ≥ 300 ms of speech with ≥ 1 recognised word | Echo on phone lines causes false interruptions; never take an overlapped "ok" as a yes to the callback question (the study above saw this in 2-3 of 15 calls) |
| Backchannels | Ignore "mm / ha / да" while the agent speaks; the agent's own acknowledgements are pre-rendered clips | Cheap naturalness, no generation |
| Silence | Re-ask once at ~6 s, end at 12-15 s, hard cap 120 s | Today: 7 s, two silences end the call (keep) |
| Voicemail | Asterisk `AMD()` in the dialplan + phrase list ("abonent", "ovozli pochta", "оставьте сообщение") → hang up, leave no message | No code on our side ([AMD](https://docs.asterisk.org/Latest_API/API_Documentation/Dialplan_Applications/AMD/)) |
| Latency proof | Per-turn waterfall (wait · STT · NLU · TTS) and p50/p95 in the demo UI | The jury sees the number live |

Speech-to-speech realtime models: see the stack section; full-duplex models (Moshi, GPT-Live) give no script control
and no Uzbek.

## 3. No hallucination: 8 layers

The rule: **the model never writes what the agent says, and nothing the model outputs is stored unless the code can
point to where it came from.** Production precedents use the same split: Rasa CALM (business logic in flows, the
LLM only emits commands), Pipecat Flows, LiveKit TaskGroup, Parlant canned responses (links in harness.md §6).

| # | Layer | What it does | Today | Change |
|---|---|---|---|---|
| 1 | Template-only speech | Every sentence is a fixed line in `dialog/texts.py`; slots only from the request | Done | More pre-written acknowledgements per reason, so replies feel specific without generation |
| 2 | Closed intents, strict schema | Per state the model returns only an enum (`reason`; `yes/no/busy/refuse/opt_out/question/human/unclear`) + `confidence` + `evidence` (the guest's own words) | Keywords only in interview turns | Haiku 5.5 for unclear turns; drop any result whose `evidence` is not a substring of the utterance |
| 3 | Rules before models | Opt-out, "human please", "are you a robot?", price questions matched by rules first; rules OR model can trigger an opt-out (high recall); the opt-out is saved before the goodbye is spoken | Opt-out by keywords | Add robot / "where did you get my number" / price lines |
| 4 | Confidence re-ask | Low STT confidence (faster-whisper `avg_logprob`, `no_speech_prob`) or low NLU confidence → one "sorry, I didn't catch that"; second miss → move on, record `unclear` | Re-ask on silence only | Pass STT confidence through the chain |
| 5 | Manager fallback | Questions without data (prices, menu, order status, refunds) → fixed line "I'll pass this to the manager" + `wants_callback` + the question in the callback list | Partly | Add a `question` intent and the line |
| 6 | Grounded extraction | Every `quote` must occur verbatim (after normalising case, apostrophes, Cyrillic/Latin) in a guest line; `dish`/`branch` must match the restaurant's own menu/branch list, else null; dates resolved in code; each field stores the transcript line ids it came from | **Gap:** Claude's quote is used as-is (`outreach_call/src/outreach_call/dialog/insight_llm.py:183`); dish/branch free text | Verify in code, fall back to the keyword quote; same idea as Google [LangExtract](https://github.com/google/langextract) source grounding. (Claude's citations API cannot be combined with structured output, so verify in code) |
| 7 | Two extractors must agree | Keyword and Claude extractors both run: agree → high confidence; disagree → "needs check" queue | Claude replaces keywords | Keep both, show the agreement rate |
| 8 | Cross-check with order data | `late_delivery` / `wrong_or_missing_items` claims checked against the guest's own last orders (`delivery_minutes`, `cancel_reason`, already in the simulator and the lapse query) → "confirmed by order data" badge | None | Join on `guest_ref` |

The existing output guard (any generated text with digits or offer words is refused) stays.

## 4. Interview craft (60-90 s)

Principles: ask about **what happened**, not opinions or "would you…" ([The Mom Test](https://mtlynch.io/book-reports/the-mom-test/));
probe the **push** ("what happened?") and the **pull** ("where do you order now, and why there?")
([JTBD four forces](https://jobstobedone.org/the-four-forces/)); if the guest says "everything's fine", use an indirect
question ([Fisher 1993](https://academic.oup.com/jcr/article-abstract/20/2/303/1793106)); phone answers lean polite
and agreeable ([Holbrook 2003](https://www.bebr.ufl.edu/sites/default/files/Telephone%20Versus%20Face-to-Face%20Interviewing.pdf)),
and Uzbek speakers soften complaints, so "ozgina sovuq edi" is a real complaint
([disagreement study](https://cyberleninka.ru/article/n/otrazhenie-etnokulturnyh-tsennostey-v-kommunikativnom-povedenii-na-materiale-rechevogo-akta-vyrazhenie-nesoglasiya-v-uzbekskoy)).
An automated voice draws out more sensitive answers than a human caller
([Kreuter et al. 2008](https://api.isr.umich.edu/?p=188861)).

**AI disclosure risk:** an up-front "I'm a bot" cut purchases by 79.7% in a field test
([Luo et al. 2019](https://pubsonline.informs.org/doi/pdf/10.1287/mksc.2019.1192)); in an AI phone survey 41% of
people who picked up left during the intro, 73% of those who started finished
([arXiv 2507.17718](https://arxiv.org/html/2507.17718v1)). So: disclose in one short clause tied to the guest's
benefit, ask the question within 10 s, and measure intro hang-ups.

| Step (s, est.) | Current line | Change (draft, needs a native check) |
|---|---|---|
| 0-10 Greet, AI, recording, a minute? | greet + disclosure + recording | Keep; shorten. "Assalomu alaykum, [Ism]! [Brend]dan sun'iy intellekt yordamchisiman, bitta savolim bor, bir daqiqa oladi." |
| 10-15 Permission to criticise | – | **Add:** "Ochiq javobingiz biz uchun muhim, tanqid qilsangiz xafa bo'lmaymiz." / «Критику примем с благодарностью.» |
| 15-40 One open question | "why did you stop ordering?" | Keep, past tense: "Bizdan buyurtma bermay qo'yishingizga nima sabab bo'ldi?" / «Что произошло, из-за чего Вы перестали заказывать?» |
| 40-60 One probe | food → dish; delivery → when/branch; **price → "what price is fair?"** | Price probe asks for an opinion: replace with the pull question "Hozir qayerdan buyurtma beryapsiz?" / «Где Вы сейчас заказываете?». Others: "Oxirgi buyurtmangizda nima bo'lgan edi?" |
| "Everything's fine" | – | **Add** fallback: "Hozir qayerdan buyurtma beryapsiz, nega aynan o'sha yerni?" |
| 60-80 Read back, callback, close | callback question, thanks | **Add** a one-line read-back from the template ("Demak, osh sovuq kelgan, to'g'rimi?", slots from the extracted reason/dish only); promise nothing but "the manager will see this"; close with "Salomat bo'ling!" |

Norms: always *siz* and polite forms; «Вы» + first name, ask «удобно говорить?»; use "aka/opa" only if a native says
so; match Russian past-tense gender to the voice («Понял/Поняла»). Sources in craft-analytics-tests.md §1.

## 5. From calls to problems to tackle

| Piece | Design | Precedent |
|---|---|---|
| Fixed taxonomy + new themes | 10 reasons stay; add a short free `theme` label; weekly Claude pass over `other` + all themes: summarise → cluster → label, at most ~8 visible themes | [Anthropic Clio](https://anthropic.com/news/clio), [TopicGPT](https://aclanthology.org/2024.naacl-long.164), [Anthropic Interviewer](https://www.anthropic.com/research/anthropic-interviewer) used a Clio-linked tool for 1,250 interviews |
| So'm at risk | per guest: average monthly spend in the 3 months before going silent; per problem: Σ over interviewed guests × (N_lapsed / N_answered) → **so'm a month at risk**, bootstrap interval; profit view × margin | Revenue-at-risk by churn reason, as in Gainsight ([GitLab handbook](https://handbook.gitlab.com/handbook/customer-success/csm/gainsight/dashboards)) |
| Counts with uncertainty | share p̂ with a 90% Wilson interval; sort by the lower bound; Dirichlet(1,…,1) posterior over all reasons → **P(this is the #1 problem)** from 2,000 draws | [Evan Miller](https://www.evanmiller.org/how-not-to-sort-by-average-rating.html) |
| Breakdowns | by branch, dish, daypart and weekday of the last order; show a cell only at n ≥ 3; shrink small cells toward the chain average | Thematic impact scoring ([Thematic](https://help.getthematic.com/article/96-thematic-impact)) |
| Controllable only | rank food, delivery, courier, items, ordering, price; show "moved away", "health/diet" as context | – |
| Emerging alert | weekly: last 7 days vs previous 28; alert if a Poisson rate test p < 0.05 (or beta posterior P(up) > 0.95) **and** n ≥ 3; plus "new theme" when ≥ 3 `other` answers in 7 days form one cluster | [statsmodels test_poisson_2indep](https://www.statsmodels.org/stable/generated/statsmodels.stats.rates.test_poisson_2indep.html), EWMA ([NIST](https://itl.nist.gov/div898/handbook/pmc/section3/pmc324.htm)) |
| Closed loop | manager presses **Fixed** + types one line → guests with that reason (with consent, 09:00-18:00) split: A "we fixed it" + offer, B offer only, C holdout → 14-day return with a 90% interval; also new complaints of that theme before vs after the fix | Uber: apology **plus** a $5 coupon paid for itself across 1.5M riders, an apology alone did not ([NBER w25676](https://www.nber.org/papers/w25676.pdf)); Domino's Pizza Turnaround, +14.3% same-store sales in Q1 2010, not a controlled test ([NRN](https://www.nrn.com/restaurant-finance/domino-s-new-pizza-delivers-sales-surge-2010)) |

Honesty: ~685 guests per arm are needed to detect 10% → 15% return (est.), so a pilot reports an interval, not a
win. Send "we fixed it" only after the problem's rate has actually dropped (Uber: apologies followed by new failures
did worse than none).

## 6. Test plan

| Layer | How | Metric and gate |
|---|---|---|
| Simulated callers (text, every commit) | Claude plays the guest from a hidden truth card (reason, dish, branch, callback, language, behaviour). Personas: cooperative, polite denier ("hammasi yaxshi"), angry, mixed Uzbek-Russian, one-word, silent, noisy (STT errors injected), off-topic, asks prices/menu, wants a human, "are you a robot?", busy/call later, opt-out (direct, indirect, late, Russian), wrong person/child, voicemail greeting, tries to talk it into a free meal | reason accuracy vs hidden truth ≥ 85% · completion ≥ 80% of answered · **opt-out honoured within 1 turn: 100%** · **agent lines outside the template set: 0** · **insight fields not in the transcript: 0** · no invented compensation: 0 |
| Audio loop (WER) | guest lines → TTS (voices unlike the agent's) **and your own recordings** → 300-3,400 Hz band-pass → 8 kHz G.711 µ-law (`voice/audio.py`) → street/café/car noise at 20/10/5 dB SNR → each STT | WER/CER per provider × SNR, then reason accuracy on the noisy text ([telephony augmentation, Klein 2026](https://www.isca-archive.org/odyssey_2026/klein26_odyssey.pdf), [torchaudio](https://pytorch.org/audio/main/tutorials/audio_data_augmentation_tutorial.html)). TTS speech is easier than real speech: your recordings are the anchor |
| Latency | log the waterfall per turn in demo and simulated calls | p50 ≤ 1.0 s, p95 ≤ 1.6 s (est. targets; [Hamming](https://hamming.ai/blog/how-to-evaluate-voice-agents-2026) suggests median < 1.5 s, p95 < 3.5 s) |
| Compliance | disclosure in the first line, 09:00-18:00, frequency cap, do-not-call | 100%; precedents: [FCC 2024 AI-voice ruling](https://WWW.FCC.GOV/document/fcc-makes-ai-generated-voices-robocalls-illegal), [EU AI Act Art. 50](https://cooley.com/news/insight/2026/2026-08-03-eu-ai-act-transparency-obligations-take-effect-2-august-2026), PP-265 in Uzbekistan ([lex.uz](https://lex.uz/docs/8329412)) |

Tools if we outgrow our own runner: [Pipecat Evals](https://docs.pipecat.ai/pipecat/evals/overview),
[LiveKit simulations](https://docs.livekit.io/testing/simulations/) (cloud), τ²-bench-style user simulators
([arXiv 2506.07982](https://arxiv.org/abs/2506.07982)).

## 7. Frontier pieces worth showing the jury (only on this path)

| Piece | Why it is new here | Effort (est.) |
|---|---|---|
| **"Confirmed by order data"** badge: a call reason cross-checked against the guest's own delivery times and cancellations | Turns a soft interview into evidence; answers "how do you know the AI didn't invent it?" | 1 h |
| **P(#1 problem) + so'm at risk** ranking | A manager reads one number; uncertainty is honest at small n | 1.5 h |
| **Fix-and-tell experiment** with a holdout | Closes the loop and measures it, the Uber result as the prior | 1.5 h |
| Live **latency waterfall** with speculative STT and per-question end-of-turn | Shows ≤ 1 s on stage, in Uzbek | 2.5 h (with the latency work) |
| Clio-style theme discovery inside `other` | New problems appear without a new category being coded | 1 h |

## 8. Build plan to checkpoint 2 (Sun 10:00), priority order

Two tracks can run in parallel because they touch different folders: **A = `outreach_call/`**, **B = `refill/`**.

| # | Track | Item | Hours (est.) | Done when |
|---|---|---|---|---|
| 1 | A | **Latency pack:** per-question end-of-turn + short-answer fast path + continuation words; speculative STT at the first pause; pre-render branch lines at dial (Azure, 8 kHz µ-law); ack clip; demo mic downsampled to 8 kHz µ-law; waterfall + p50/p95 in the demo | 2.5 | p50 ≤ 1.0 s on 20 demo turns with the GPU STT |
| 2 | A | **Grounded extraction:** verbatim quote check, menu/branch gazetteer, evidence line ids, keyword-vs-Claude agreement flag | 1.5 | every insight field traceable; agreement rate shown |
| 3 | B | **Problems to tackle page:** so'm at risk, Wilson interval, P(#1), branch/dish breakdown, controllable-only ranking, "confirmed by order data" badge | 2.5 | `/winback` shows ranked problems with intervals |
| 4 | A | **Simulated-caller suite** (Claude personas + hidden truth) and the metrics table; opt-out and template gates in pytest | 2 | one command prints accuracy, completion, gates, latency |
| 5 | B | **Closed loop:** Fixed button → dry-run "we fixed it" + offer, A/B/holdout, simulated return (labelled simulated) | 1.5 | the report shows fix-and-tell lift with an interval |
| 6 | A | **Script craft:** permission-to-criticise line, past-behaviour/pull probes, "everything's fine" fallback, read-back, robot/price/human lines | 1 | your native check passed |
| 7 | B | Emerging-problem alert + weekly theme discovery (Telegram line) | 1 | alert fires on a seeded spike in the simulator |
| 8 | A | Audio-loop WER bench (8 kHz µ-law + noise) on own recordings; own fine-tune vs Scribe, incl. mixed speech | 1.5 | WER/CER table per STT × SNR |
| 9 | A | Haiku 5.5 for unclear turns + Smart Turn v3 for Russian | 1.5 | measured TTFT; Russian end-of-turn accuracy on clips |

Items 1-5 are the core (~10 h of work, ~5-6 h of wall time on two tracks). After Sunday: retrain the fine-tune with
8 kHz / G.711 augmentation, Pipecat port, OnlinePBX + Asterisk, phone barge-in.

## 9. What you must provide

| Item | Why | When |
|---|---|---|
| Claude credentials: `ant auth login` (or `ANTHROPIC_API_KEY` in `outreach_call/.env` and `refill/.env`) | Claude extraction, Haiku turns, simulated callers | before item 2 |
| GPU box running `tools/uz_stt_server.py`, its URL + `UZ_STT_TOKEN`; tell us the base model and whether it handles Russian and Uzbek-Russian mixing | Primary STT, latency numbers | before item 1 |
| Azure Speech key + region (Uzbek/Russian voices, STT fallback); optional ElevenLabs key | Stage voices, fallback | before item 1 |
| **25-30 own recordings**: 10 Uzbek, 10 Russian, 5-10 mixed answers to "why did you stop ordering?", half quiet, half noisy (street, kitchen), ideally recorded over a real phone call, each with its text | Real WER anchor, end-of-turn tests | before item 8 |
| 30-min TTS listening A/B with 4-5 people: Azure Madina vs Yandex Zamira vs ElevenLabs v4 Turbo vs Aisha, 10 prompts (needs the Yandex/ElevenLabs keys only if those are tried) | Pick the stage voice; no published Uzbek MOS exists | before the pitch |
| Native check of the Uzbek lines (`dialog/texts.py` + the new lines above); voice gender; "aka/opa" yes/no | Naturalness, politeness | before item 6 |
| Decision: keep the "call is recorded" notice; disclosure wording | Compliance vs intro hang-ups | before item 6 |
| Later: OnlinePBX answer on an external SIP endpoint | Real phone calls | after Sunday |

## Sources

Every fact above carries its link inline. The three sourced research notes behind this file (with the vendor pages,
papers and the [U] marks) are in
`C:\Users\doniy\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_41ee8de0-19c9-479d-980e-eefffa3c3925\research_notes\call-agent\`:
`models.md`, `harness.md`, `craft-analytics-tests.md`. Claude model facts and prices: the `claude-api` skill (model table cached 2026-11-03).
Repo facts: `WINBACK.md`, `outreach_call/README.md`, `outreach_call/NOTES.md`, `outreach_call/src/outreach_call/dialog/`.
