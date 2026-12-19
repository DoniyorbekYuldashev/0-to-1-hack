# Refill demo: quiet-hours offers, win-back SMS, Mindbox-style measurement

Refill is an AI growth agent on top of Delever, not a competitor. It uses Delever's data and channels. Refill decides who
gets which offer and when, and proves the result against control groups.

The demo runs on the simulator and is **dry-run by default**: no push, Telegram message or SMS is sent.

- **Quiet-hours offers** (main feature). For each branch, Refill compares tomorrow's hourly forecast with kitchen
  capacity and finds the quiet 2–3 h slot.
  - **Who:** guests in the branch area whose habits fit the slot and who respond to a discount (uplift tiers
    high/medium/none). Guests who would order anyway get no discount.
  - **The offer:** a time-limited discount or a free dish, kept under the margin floor and the budget.
  - **Never:** a branch at capacity, or a stop-listed dish.
  - **Sending:** push → Telegram → SMS. Results are measured against a local control and the 5% global control.
- **Win-back.** Finds lapsed guests by their own rhythm and sends each an SMS with a unique promo code, within budget
  and against a control group. Results are reported per segment.
- **Measurement (Mindbox-style).**
  - A fixed **5% global control** never gets any campaign. The "Refill earned you" counter is measured against it.
  - A **local control** per campaign: 50/50 under 2,000 eligible guests, otherwise 90/10. It switches off once the
    effect is proven (95% CI above 0 and n ≥ the guests needed for the effect size).
  - A **margin guardrail** on every report.
  - A **weekly frequency cap per guest** across all campaigns: ≤2 messages, ≤1 SMS.

**AI interview calls were removed in the pivot.** That removed wave 2, the "why guests left" report, problem ranking,
the "we fixed it" loop, the voice demo and the call step on the site. `outreach_call/` stays in the repo with its tests
passing, but no flow, command, page or deploy service uses it.

## Commands (Windows PowerShell)

One-time demo data: 12 months, 18k guests, 3 branches, stop-list included. Stop `refill up`/`refill web` first.

```powershell
cd refill; uv run refill simulate
```

**Quiet hours, end to end.** It plans tomorrow, sends dry-run, simulates the day from the hidden truth, measures
against the controls, and prints the brief lines plus the results:

```powershell
cd refill; uv run refill quiet
```

Options:
- `--plan-only`: plan without sending.
- `--day today|tomorrow|YYYY-MM-DD`
- `--budget 1000000`
- `--branch b_chilonzor` (repeatable)
- `--control 0.1`: override the local control share.
- `--max-discount 20`
- `--seed 7`
- `--no-services`: no SMS service, in-process dry-run.
- `--json`

If `refill up` holds the database, the command runs inside the server (`POST /api/quiet/run`).

**Win-back** (SMS only):

```powershell
cd refill; uv run refill winback
```

Options:
- `--budget 1000000`
- `--control 0.2`
- `--window 7`
- `--truth neutral`: segment check, see "Proof".
- `--no-services`
- `--json`
- `--report`: print the latest report only.

**Morning brief.** Quiet-hours plan first, then win-back and "Refill earned you":

```powershell
cd refill; uv run refill brief
```

**SMS service + dashboard** (Ctrl+C stops both):

```powershell
cd refill; uv run refill up
```

- Dashboard: <http://127.0.0.1:8700/>
- **Quiet hours**: <http://127.0.0.1:8700/quiet>. Per-branch forecast before/after vs capacity, tiers, offer texts,
  results vs controls.
- **Win-back**: <http://127.0.0.1:8700/winback>
- **Proof on real data**: <http://127.0.0.1:8700/proof>
- Telegram (owner chat): `/brief`, `/quiet`, `/winback`, `/earned`, `/approvals`. The brief's button approves the
  quiet-hours launch (`launch_quiet_hours`).

**Public walkthrough** (isolated copy of everything, dry-run, read-only gateway):

```powershell
cd site; uv run refill-site stack
```

Open <http://localhost:8703/>. The page goes problem → analysis → offers (shown, not sent) → results vs control groups
→ proof.

Tests:

```powershell
cd refill; uv run pytest -q
```

```powershell
cd site; uv run pytest -q
```

```powershell
cd outreach_sms; uv run pytest -q
```

```powershell
cd outreach_call; uv run pytest -q
```

## Current numbers (simulator, plan for Sun 2026-12-20)

| | |
|---|---|
| Quiet slots | Yunusobod 10:00–13:00 at 30% load · Chilonzor 15:00–18:00 at 31% · Mirzo Ulug'bek 15:00–18:00 at 32% |
| Offers | 6,771 (push 4,291 · Telegram 1,327 · SMS 1,153); free dish 5,803, −15% 882, −20% 86; margin floor 35% |
| No discount | 3,448 guests (not sensitive or would order anyway): ~0.4M so'm saved vs a blanket −15% |
| Controls | local 765 (large segment → 90/10), global 5% = 410 |
| Plan expected | +106 orders (~12 shifted from other hours), +4.0M so'm margin, 0.92M spend |
| Measured vs local control | 5.2% vs 3.1% ordered = **+2.1 pp [95%: +0.8 … +3.4]**, **+142 orders [+51 … +233]**, +123 in the slot, cannibalization −19 [−100 … +62] (≈0) |
| Margin | +4.3M so'm after discounts and channel costs [−0.4M … +9.0M]; campaign-order margin 50.1% ≥ 35% ✅ |
| Simulator truth | true +1.49 pp, measured +2.09 pp: **inside the 95% CI** |
| Win-back | 3,370 lapsed → 655 SMS + 701 local control (small segment, 50/50) + 82 global; returned 21.8% vs 7.1% = **+14.7 pp**, +96 returned [72 … 120], margin 45.5% ✅; true +14.4 pp, inside the CI |

Re-running gives slightly different numbers: the frequency cap counts the other campaign's contacts from the past 7
days, so a guest who just got a win-back SMS gets no SMS offer.

## 4-minute demo script

1. **Problem** (0:00–0:30, site step 1 or dashboard). "At dinner orders queue; after lunch the kitchen is half empty.
   The usual fix is '−20% for everyone'. It pays guests who'd order anyway, and nobody measures it."
2. **Analysis** (0:30–1:20, `/quiet` charts).
   - "Per branch, tomorrow's hourly forecast (LightGBM, ~8% daily WAPE) against kitchen capacity. Yunusobod is at 30%
     from 10 to 13, Chilonzor and Mirzo Ulug'bek at about a third from 15 to 18."
   - "Red is what the offers add. They stop at 85% of capacity; a busy branch is never motivated."
   - Point at the tiers: "The uplift model says who reacts to a discount. 3,448 guests get nothing: they'd order anyway
     or don't care. That's 0.4M so'm not given away."
   - Point at the stop-list under each chart: those dishes are never offered.
3. **Offers and approval** (1:20–2:00).
   - Telegram brief: "Ertaga 15:00–18:00 Chilonzor ~31% yuklamada: 2 741 ta taklif, kutilgan +39 buyurtma,
     +1,5 mln so'm marja", then **Ishga tushir**.
   - Show the texts: Uzbek/Russian, personal code, valid only in the slot. "Push first, Telegram next, SMS only if
     unreachable; at most 2 messages and 1 SMS a week per guest across campaigns. Sent 09:00–18:00. Dry-run: nothing
     left the building."
4. **Results vs controls** (2:00–3:00, `/quiet` results or site step 4).
   - "765 guests got nothing (local control). Treated ordered 5.2% vs 3.1%: +142 orders, 95% interval +51 to +233."
   - "Cannibalization, orders that only moved from another hour, is about zero."
   - "Margin on campaign orders is 50%, above the 35% floor: the guardrail is green on every report."
   - "Plus the 5% global control that never gets anything: that's the 'Refill earned you' counter. Once the local effect
     is proven, the local control switches off by itself."
5. **Win-back in one breath** (3:00–3:30, `/winback`). "Lapsed by their own rhythm: 655 SMS vs 701 control. 21.8% came
   back vs 7.1%: +96 guests."
6. **Proof** (3:30–4:00, site step 5 → `/proof`).
   - "In the simulator every guest's true reaction is hidden from Refill. True lift is +1.5 points; we measured +2.1, and
     the truth is inside our interval. Win-back: true +14.4, measured +14.7."
   - "The forecast and rhythm were also validated on a real public order log, out of sample."

Before the pitch: `uv run refill simulate` (if the data is older than today's code), then `uv run refill quiet` and
`uv run refill winback` once, then `uv run refill up`.

## Real Delever data (read-only)

Refill connects to `mcp.delever.uz` with the owner's own sign-in and reads the restaurant's real orders. It never
writes: only allowlisted `get_*` / `search_*` tools can be called (`refill/delever/guard.py`). Names and phones are
dropped in memory, and guests are salted hashes. Structure and mapping: `docs/delever-schema.md`.

In the `refill` folder, on the laptop (PowerShell):

```powershell
uv run refill delever-login
```

```powershell
uv run refill delever-sync --days 60
```

60 days give each habit enough visits to have a rhythm (about 110 read calls per day of history). Then open `http://127.0.0.1:8700/delever`, which works on the local dashboard only. The page shows:
- what was read, and the Delever structure learned;
- the patterns found: aggregator vs own channel, quiet hours per branch, drifting regulars, who needs a discount and
  who does not, promo-day spikes, dishes sold together, stop-list conflicts;
- **habits that went quiet**: guests who still order but dropped one habit: weekday lunch, a dish they always
  added, or the restaurant's own bot (now via aggregators). These are the easiest to win back: they did not leave the
  restaurant, they lost one habit;
- personal offers within a budget, with each guest's chance to order anyway, the extra chance from the offer, the
  plan's payoff range, the chance it pays off, break-even, control groups, and the "15% to everyone" comparison;
- for every offer: a personal promo code, the send time (09:00–18:00 only), the validity, and the message in Uzbek
  and Russian; "Download send list" exports them (dry-run). The restaurant creates the codes in Delever and sends
  through its own bot or app;
- "Check measured result": after the next sync, guests who got the offer vs the control group (who ordered, 95%
  interval, extra orders, money kept after food cost and discounts).

The habit engine (`refill/delever/routines.py`) treats every place a guest returns to the same way: a time of day, a
dish, a channel, and, once Delever gives data from several restaurants, each restaurant ("orders from A every week
and B every 10 days; C used to be monthly and is now two months late"). Only the place kinds change.

Commands: `uv run refill delever-offers --goal routine --export send_list.csv`, then after the offers went out and a
new sync, `uv run refill delever-measure`.

What is measured and what is assumed:
- The "orders anyway" model is trained on the restaurant's own earlier weeks and back-tested on the latest week.
- The offer effect is a prior from public randomized tests until the local control group measures it.
- Aggregator commission is an assumption, editable on the page.

For a demo without signing in, run `uv run refill delever-sync --fixture`, which uses fake people in the real data shape.

## What is simulated and what is real

| Part | Status |
|---|---|
| Guests, orders, branches, stop-list, hourly habits | simulator data. The computation is real and runs on Delever data through the adapter |
| Hourly forecast, capacity, quiet slots | real logic (LightGBM, learned capacity); validated on a real order log (`/proof`) |
| Discount sensitivity (uplift S-learner), offer depth, margin floor, budget, 85% capacity cap | real logic |
| Control groups, frequency cap, measurement (incremental orders, margin, cannibalization, guardrail, CIs) | real logic |
| Push / Telegram / SMS sending | dry-run (SMS service with a fake provider; push/Telegram recorded only) |
| Who orders after an offer, who returns after an SMS | **simulated** from hidden truth tables (`quiet/simtruth.py`, `winback/simtruth.py`); the measurement never reads them |
| Planner's expected orders | planning assumptions (listed in each plan's `assumptions`), calibrated on the simulator |
| Costs | dry-run "would-be" costs from the channel price config; never counted as spend |
| Real Delever orders (patterns, guest rhythm, "orders anyway" model, offer plan) | **real**, read-only sync (`refill delever-sync`); offer effect is a prior until a control group measures it |
| Result matching on real data | by promo code from Delever orders: not built yet (the simulator draws outcomes) |
| AI interview calls | removed. `outreach_call/` is kept but unused |

## Rules kept

- Sends only with consent, 09:00–18:00 Asia/Tashkent (the offer itself may be valid later); opt-outs apply at once.
- `dry_run` is on by default everywhere. The public site forces dry-run and is read-only, with rate limits.
- No phone numbers in code, fixtures, logs or databases; tests use fake `+998 00 …` numbers; offer texts are scrubbed.
- Keys go only in each folder's `.env`, typed by the user.
