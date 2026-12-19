# Qayt win-back funnel: bring back guests who stopped ordering

Qayt finds guests who used to order regularly and went silent, measures what a coupon really does for them, calls
those it did not bring back to ask **why**, and gives managers a "Why guests left" report. Delever already sends SMS
and has a call center; Qayt is the decision and proof layer on top: who to contact, with what, how much it really
returned (vs a control group), and what to fix.

Everything below runs on the simulator, **dry-run by default**: no SMS is sent and no phone is dialed.

## Commands (Windows PowerShell)

One-time demo data (12 months, 18k guests; skip if `qayt/var/qayt.duckdb` exists):

```powershell
cd qayt; uv run qayt simulate
```

**The whole funnel, end to end** (starts the SMS and call services if they are not running, runs steps 1-5 through
them, prints the manager report, sends it to Telegram if `TELEGRAM_BOT_TOKEN` and an owner chat are set):

```powershell
cd qayt; uv run qayt winback
```

Options: `--budget 1000000` (so'm, covers SMS + discounts on redemption + a call reserve), `--reserve 0.15`,
`--control 0.20`, `--holdout 0.10`, `--window 7`, `--truth neutral` (see "proof" below), `--no-services`
(in-process fallbacks, no HTTP), `--json`.

**Services + dashboard + voice demo** in one command (Ctrl+C stops all):

```powershell
cd qayt; uv run qayt up --ignore-hours
```

- Dashboard: <http://127.0.0.1:8700/> · **Why guests left**: <http://127.0.0.1:8700/winback> (refreshes every 2 s)
- Voice demo: <http://localhost:8702/demo> → pick **Interview**
- `--ignore-hours` only lets the browser demo run outside 09:00-18:00 (marked in the call's events); the contract API
  never ignores the window. While `qayt up` runs, `uv run qayt winback` runs the funnel inside the server.
- Telegram: `/whyleft` in the owner's bot chat shows the same report.

Tests:

```powershell
cd qayt; uv run pytest -q
```

```powershell
cd outreach_sms; uv run pytest -q
```

```powershell
cd outreach_call; uv run pytest -q
```

## The funnel

1. **Lapsed guests, by their own rhythm** (`qayt/qayt/winback/lapse.py`): >= 4 orders, silent for >= 3x their own
   median gap (and >= 14 days, <= 180 days). Tagged **abrupt** (regular, then sudden silence) or **fading** (the last
   gaps had already grown >= 1.75x). Counts per segment.
2. **Wave 1: SMS with an offer, within the budget** (`funnel.py`): unique promo code per guest; discount 10/15/20%
   chosen by the planner's profit formula (uplift x margin - discount to guests who would come anyway - SMS cost)
   and never below the owner's margin floor; ~20% random control gets nothing. Sent through the SMS service
   (dry-run). After the 7-day return window (simulated): return rate vs control **per segment** with a 90% interval,
   the difference between segments, cost per returned guest and per *extra* returned guest.
3. **Wave 2: AI interview call** to non-responders with call consent, ranked by past value, within the remaining
   budget (the reserve is protected even if redemptions overrun); 10% holdout is not called. New call purpose
   `interview`: greeting, AI disclosure, recording notice → "why haven't you ordered for a while?" → one probe →
   "may a manager contact you?" → thanks. No discount. Opt-out honored at once. Uzbek Latin, Cyrillic, Russian.
4. **Transcribe and extract** (call service): Claude `claude-opus-5-5` (structured output) or the offline keyword
   extractor turns the transcript into an insight: reason (10 categories), dish / branch / date, sentiment, one-line
   summary, short quote, wants a manager callback. Phone numbers scrubbed; only the insight leaves the call service;
   Qayt stores it by `guest_ref`.
5. **Manager report**: Telegram (console fallback) and the `/winback` dashboard page: funnel, top reasons with
   quotes, by branch and dish, the callback list by `guest_ref` (look the guest up in Delever), and the proof number.

Contract: `docs/outreach-contract.md` **v1.2** (`purpose`, `simulate.now`, interview simulation, Result `insight`,
`POST /internal/outreach_result`).

## Pitch demo script (about 3 minutes)

1. **The problem** (20 s): "Delever's trigger sends the same coupon to everyone silent for 30 days. Some guests left
   because of price, a coupon brings them back. Others left because the food came cold. A coupon will not fix that,
   and nobody asks them."
2. **Run it** (40 s): `uv run qayt winback` (about 10 s; or open `/winback`). "3,370 guests are 3x late against
   *their own* rhythm. 1M so'm: 566 SMS with personal codes, 147 in a control group that gets nothing. 19.1% came
   back vs 6.8% in control: +12.3 points, 9,565 so'm per returned guest."
3. **What the coupon really did, per segment** (30 s): "Fading guests: +14.9 points vs control. Guests who stopped
   abruptly: +5.1, and the interval crosses zero (-3.3..+13.4). We measured it; we did not assume it."
4. **Ask the rest why** (60 s, live): open <http://localhost:8702/demo>, pick **Interview**, press *Call me*. Someone
   plays a guest: "Oxirgi marta ovqat sovuq keldi, bir soatdan ko'proq kutdim" ("last time the food arrived cold,
   I waited over an hour"), answers the probe ("Chilonzor filialidan, osh edi"), and says yes to the manager
   callback. Hang up. About a second later the `/winback` page flashes under **Jonli intervyular**: **Late delivery /
   arrived cold**, the quote, Osh, Chilonzor, "manager should call", source Claude (or keywords offline).
5. **Proof** (30 s): "In the simulator every lapsed guest has a hidden true reason. The 53 interview calls recovered
   the reason mix with 95.3% overlap (`Sabablar haqiqatga mos` tile). Run it with `--truth neutral` and the segment
   difference shrinks to +1.7 points and is no longer significant: the measurement does not echo our assumption."
   (After `--truth neutral`, run `uv run qayt winback` once more so the dashboard shows the main run.)

### Before the pitch

- Start everything once with `uv run qayt up --ignore-hours` and do **one rehearsal call per language** (Uzbek Latin,
  Cyrillic, Russian) in the voice demo: the first Edge TTS synthesis of each new line is slow; after that the lines
  are cached.
- Claude insight extraction needs credentials in the call service's environment, set by you (`ant auth login`, or
  `ANTHROPIC_API_KEY` in `outreach_call/.env`). Without them the offline keyword extractor runs and the insight card
  says "keywords (offline)"; the rehearsed cold-food interview is classified correctly either way.
- Keyboard mode (**Guest speaks via → Keyboard only**) is the safe fallback if the room's microphone or the STT fails.

## What is simulated and what is real

| Part | Status |
|---|---|
| Guests, orders, rhythm, abrupt/fading tags | simulator data (real computation; works on Delever data via the adapter) |
| Discount sizing, margin floor, budget, control/holdout assignment | real logic |
| SMS sending | SMS service, dry-run (fake provider); live needs `SMS_DRY_RUN=false` + Eskiz/PlayMobile |
| Who returns after the SMS | **simulated** from each guest's hidden reason and price sensitivity (`simtruth.py`) |
| Hidden reason mix (abrupt: more bad-experience/moving; fading: more price/competition) | **an assumption of the simulator**, switchable with `--truth neutral` |
| Interview calls in the funnel | call service, dry-run: real script state machine, the guest's answers simulated from the hidden reason |
| Voice demo interview | real: a person talks in the browser (STT, script, TTS); nothing is dialed |
| Insight extraction | real: Claude when credentials exist (`ant auth login` or `ANTHROPIC_API_KEY`), keyword extractor otherwise |
| Costs | dry-run "would-be" costs from the services' price config; never counted as spend |
| Live calls | not wired (no carrier yet; see `outreach_call/NOTES.md`) |
| Return matching on real data | by promo code from Delever orders: not built yet (the simulator draws returns) |

## Rules kept

- SMS and calls only with consent and only 09:00-18:00 Asia/Tashkent (also on the simulated clock); opt-outs at once.
- `dry_run` on by default everywhere; `simulate` is honored only in dry-run.
- No phone numbers in code, fixtures, logs or databases; fake `+998 00 …` in tests; quotes are scrubbed.
- Keys only in each folder's `.env`, typed by the user.
