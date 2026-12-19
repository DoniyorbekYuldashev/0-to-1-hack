# Refill: going deep on guest retention and profit recovery

19 December 2026 · Prepared by Claude for Doniyor, from five research notes and the Refill repo (ARCHITECTURE.md, README.md, NOTES.md)

## 0. Bottom line

- **The path.** Refill becomes the decision and proof layer on top of what Delever already runs: the sleeping-guest trigger, promo codes, bot messages and mailings. Refill decides *who* gets *which* offer and *when*, then proves the net profit against a holdout. Delever executes every send. Nothing Delever sells gets rebuilt; Delever's features listed on [delever.uz](https://delever.uz) (RFM, triggers, promo codes, cashback, push/SMS, Telegram bot) are Refill's inputs and action channels.
- **The most important finding: the deep move is proof, not a fancier model.** DoorDash's S-learner had a 31.81% Qini in-sample but only 0.49% out-of-sample, and DoorDash moved to DML (8.03%) ([DoorDash KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf)). Refill's uplift model is an S-learner that has only been checked against its own simulator (NOTES.md). An honest out-of-sample replay is its biggest credibility gap, and the cheapest one to close.
- **Top 3 before Sun 10:00 (about 8–11 h, estimated):**
  1. Policy replay: Refill vs Delever's trigger vs blanket discount vs random, plus an out-of-sample Qini.
  2. A personal-rhythm gate that decides who gets an offer and when it is sent.
  3. A "Can we prove it at your size?" card with CUPAC and a prior learned from the Delever network.
- **Why Delever needs this.** On its own, a 2,000-guest venue with a 10% control can only detect a lift of 5.8 percentage points or more. (Two-proportion power calculation from the research notes, assuming an 8% 7-day return baseline, α=0.05, 80% power.) Pooling evidence across Delever's 1,400+ venues is how small venues get proof, and only Delever's network can supply it.
- **The white space is real.** Among the restaurant marketing vendors reviewed, none documents margin-aware per-guest offer sizing or promo-budget allocation. Thanx comes closest, with A/B tests that lower the discount rate ([Thanx](https://thanx.com/reduce-discount-dependency)). Holdouts exist mostly in enterprise tools; Klaviyo's global holdout requires more than 400k profiles ([Klaviyo](https://www.klaviyo.com/product/whats-new/global-holdout-groups)).

## 1. Depth ladder

Each level reuses the one below it, and every level stays on one path: who, with what, when, and proof. All hours are estimates (from the methods notes or mine), not sourced figures.

| Level | What it adds (one sentence) | Why it's wow (owner or jury) | Real-world evidence | Delever data needed | Build effort (h, est.) | Demo moment |
|---|---|---|---|---|---|---|
| **1. Now: targeting + control** | Per-guest uplift (S-learner) per discount × channel, a margin-floored planner with a budget curve, a 10% control, a bootstrap CI and a wasted-discount detector. | The owner sees *extra* returns vs a control, not "attributed sales". | Same two-step design as DoorDash (uplift, then reward = uplift − λ·cost) ([KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf)) and Uber ([PMLR 2019](https://proceedings.mlr.press/v104/du19a/du19a.pdf)). | Orders (guest, time, total, discount, promo code, source). Randomized sends come from the simulator for now. | Built | Morning brief: who to bring back, which offer, extra returns vs control, profit, one tap. |
| **2. Who + when: personal rhythm** | Each guest's own order gap (an overdue ratio now, BG/NBD P(alive) later) gates and times the offer: persuadable *and* overdue guests get it; guests on their normal rhythm and guests who are long gone don't. | Delever's fixed "sleeping N days" trigger becomes personal. | High-risk customers are often not the ones who respond, so target responders ([Ascarza 2018](https://doi.org/10.1509/jmr.16.0163)). Guests on a 61–75-day cycle make a 60-day win-back look successful by default ([Paytronix](https://www.paytronix.com/blog/your-campaign-results-might-be-lying-to-you)). BG/NBD model: [Fader, Hardie & Lee 2005](http://www.brucehardie.com/papers/018/fader_et_al_mksc_05.pdf). | Order timestamps per guest; order source (aggregator guests may lack stable IDs). | 1.5–2.5 (+2–3 for BG/NBD in scipy) | Two guests, both silent for 21 days. One is 5× overdue and gets an offer at 16:30. The other is on rhythm and gets no discount. |
| **3. Proof before spending** | An out-of-sample Qini and cost curve (AUCC) for the uplift model, plus an off-policy replay (IPS/SNIPS/DR) of Refill vs Delever's trigger vs blanket discount vs random on randomized logs. | Jury: "they test their model the way DoorDash does." Owner: "my current trigger vs Refill, in so'm." | DoorDash's S-learner: Qini 31.81% in-sample vs 0.49% out-of-sample; DML scored 8.03% and was adopted ([KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf)). Doubly robust OPE: [Dudík et al.](https://arxiv.org/abs/1103.4601). Cost curve and AUCC: [Uber](https://proceedings.mlr.press/v104/du19a/du19a.pdf). | A per-send log: guest, arm, channel, assignment probability, time, outcome. The simulator has this now; real data only if Delever logs sends. | 3–4 | Bar chart of extra orders per 1M so'm for each policy, with CIs and the simulator truth next to each bar. |
| **4. Proof at your size** | Adds: a pre-launch MDE card; CUPAC on the bootstrap; an adaptive control share; a permanent holdout; logging the would-have-been offer and the effective discount for each control guest; empirical-Bayes shrinkage toward similar Delever venues. | Answers "my venue is too small to measure." Delever's network becomes the proof engine. | 2,000 guests with a 10% control gives an MDE of 5.8 pp (computed). Etsy: CUPAC cut variance 27% vs 7% for CUPED ([Etsy](https://www.etsy.com/codeascraft/reducing-experiment-duration-with-predicted-control-variates), via search summary). DoorDash: logging what the holdout would have seen cut dilution 92% ([DoorDash Ads](https://advertising.doordash.com/en-au/resources/measuring-incrementality-with-ghost-ads-at-doordash), snippet). Empirical-Bayes shrinkage: [Azevedo et al. 2019](https://www.aeaweb.org/doi/10.1257/pandp.20191003). | Guest count and pre-period orders per guest; campaign results across venues (simulated today). | 3.5–4.5 | "Can we prove it?" card: on its own the venue detects ≥5.8 pp, with a 20% control 4.5 pp, and the network prior narrows the interval further. |
| **5. Budget-optimal dose** | One shadow price λ per venue-week across guests, discount depths and channels; a discount depth for each guest chosen on a grid; pacing on outstanding coupon liability; a return's value includes the commission saved when the order lands on the venue's own Delever channel. | CFO view: spending stops where the next so'm returns less than 1 so'm, and issued-but-unredeemed codes show as a liability. | DoorDash depth optimization: lift 2.56% vs 2.21% at a cost index of 28 vs 100 ([KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf)). Uber Tarot: CP-SAT knapsack and a liability-aware pacer; v1 used ~68% of budget ([Uber](https://www.uber.com/au/en/blog/solving-multiple-knapsack/)). Meituan: Lagrangian coupon choice, +CNY 8M/yr profit ([arXiv](https://arxiv.org/abs/2406.05987)). | Weekly budget, food-cost %, promo-code issue/redeem ledger with expiry, order source, commission rates. | 3–4 (planner and budget curve already exist) | Each guest gets their own depth: same returns, less discount, plus a liability gauge. Includes a weekly autopilot budget (listed in NOTES as idea). |
| **6. Long-term + network-learning brain** | A long-term holdout reads pull-forward, the post-promo dip and each guest's discount dependency; a surrogate index maps 14-day signals to 90-day value; uplift models pooled across Delever venues (segmented by guest lifecycle) give a new venue a policy from day one. | Delever CEO: every venue's campaign improves every other venue's decisions, which only a network can do. | Deeper discounts cut established customers' future purchases ([Anderson & Simester 2004](https://www.kellogg.northwestern.edu/faculty/anderson_e/htm/personalpage_files/Papers/Long_Run_Effects_of_Promotion_Depth_on_New_versus_Established_Customers.pdf)). Starbucks: 40% fewer discounted transactions with ticket +4% ([SBUX Q1 FY25](https://s203.q4cdn.com/326826266/files/doc_financials/2025/q1/SBUX_Q1_2025_Corrected_Transcript.pdf)). Surrogate index: [Athey et al.](https://arxiv.org/abs/1603.09326). DoorDash trains separate models per lifecycle stage ([KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf)). | 90+ days of post-offer history with a discount flag; holdout results from many venues; venue features (cuisine, city, price tier). | 6–10+, after the hackathon | A new venue with zero history starts from similar venues' results, and a chart shows which campaign kept its gain at day 45. |

Levels 2–4 fit this weekend. Levels 5–6 are the roadmap and the partnership story for Delever.

## 2. Top 3 to build before Sun 10:00

| Rank | Item | Ladder level | Hours (est.) |
|---|---|---|---|
| 1 | Policy replay + honest model check | 3 | 3–4 |
| 2 | Personal-rhythm gate (who + when) | 2 | 1.5–2.5 |
| 3 | "Can we prove it at your size?" card with network prior | 4 | 3.5–4.5 |

**Build order:** #2 first, so that #1 can test whether it helps, then #1, then #3. If time runs short, drop the X-learner and CUPAC.

### #1 Proof before spending: policy replay + honest model check (3–4 h)

- **Build.**
  - Split the simulator's randomized campaign logs by time: train on older weeks, test on the last 4.
  - On the test weeks, compute (a) Qini, AUUC and Uber's cost curve for the S-learner. Optionally compare a numpy X-learner, which is designed for unbalanced arms like Refill's 90/10 split ([Künzel et al.](https://arxiv.org/abs/1706.03461)).
  - Also compute (b) IPS, SNIPS and doubly robust values, with the S-learner as the reward model and bootstrap CIs, for five policies: the Refill planner; a Delever-style trigger (no order in 30 days → the same 15% code for everyone; this is an assumed setup, so confirm Delever's real default); blanket 15%; random; and no offer.
  - Show each estimate next to the simulator truth.
  - Where it shows up: a "Proof" tab on the dashboard, one line in the brief, and an MCP tool (`replay_policies`) that Delever's AI manager can call.
- **Why it beats the alternatives.**
  - It answers the jury's first question, "how do you know?", with the method the industry uses. DoorDash validates out-of-sample and with three-arm tests ([KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf)). Lyft backtests incentives with OPE ([WSDM'22](https://unpaywall.org/10.1145%2F3488560.3510018), snippet). Doubly robust OPE is unbiased if either the reward model or the propensities are right ([Dudík et al.](https://arxiv.org/abs/1103.4601)).
  - It reuses the existing S-learner and randomized logs and adds no dependency. obp is unmaintained, sdist only ([PyPI](https://pypi.org/project/obp/)), so copy its formulas (about 40 lines).
  - It casts Delever's trigger as the baseline Refill improves, not as a rival.
- **Honesty rule.** If the S-learner wins on simulator data, say why: the simulator's uplift is smooth. Its real out-of-sample Qini comes from the first real randomized campaign.
- **Demo line.** "Before spending one so'm, we replayed last month. Delever's 30-day trigger bought X extra orders per million so'm, blanket 15% bought Y, and Refill's policy bought Z. Where we know the truth, the replay was within W of it." (Fill in X–W from the run.)

### #2 Who and when: personal-rhythm gate (1.5–2.5 h)

- **Build.**
  - For each guest, compute the median gap between orders, shrunk toward the venue median when the guest has fewer than 3 orders.
  - Overdue ratio = days since last order ÷ the guest's own gap. This gives three states: on rhythm, overdue, likely gone. Tune the thresholds on the simulator.
  - Add the ratio as an S-learner feature. The planner then offers only to guests who are both persuadable and overdue.
  - Send on the day the guest is due, at their usual hour, clipped to 09:00–18:00 (habit timing, listed in NOTES as idea).
  - The brief and `explain_guest` show the reason, e.g. "usually every 6 days, now 19 → 3× overdue; the offer adds +N pp."
- **Why it beats the alternatives.**
  - Field experiments show the highest-risk customers are often not the ones who respond ([Ascarza 2018](https://doi.org/10.1509/jmr.16.0163)), and badly targeted outreach raised churn from 6% to 10% ([Ascarza et al. 2016](https://business.columbia.edu/insights/chazen-global-insights/some-customers-are-best-left-alone)).
  - Fixed-day triggers are the norm, even in Braze's own QSR playbook (30/60 days) ([Braze](https://www.braze.com/resources/articles/ai-decisioning-qsr-churn.md)).
  - It is the cheapest upgrade an owner can see, and it needs only order timestamps.
  - Honest scope: the planner's "would come anyway" term already withholds discounts from likely returners. What this adds is timing plus a reason for each guest. Use #1 to check whether the feature raises out-of-sample Qini before claiming better targeting.
  - Check that the simulator gives guests different order rates; otherwise the demo shows nothing.
  - Skip the BG/NBD libraries: lifetimes is archived ([GitHub](https://github.com/CamDavidsonPilon/lifetimes)), btyd needs Python <3.10 ([PyPI](https://pypi.org/project/btyd/)), and pymc-marketing is heavy ([PyPI](https://pypi.org/project/pymc-marketing/)).
- **Demo line.** "Both guests have been silent for 21 days, and Delever's trigger treats them the same. Refill sees that one orders every 4 days, so that guest is overdue and gets an offer at 16:30. The other orders monthly, so that guest is on rhythm and no discount is wasted."

### #3 "Can we prove it at your size?" card with network prior (3.5–4.5 h)

- **Build.**
  - Before launch, show the venue's MDE, computed from guest count, base rate and control share.
  - Recommend a 20% control under 10k guests.
  - Add CUPAC to the existing bootstrap, using Refill's own no-offer return prediction as the covariate.
  - For each control guest, store the would-have-been offer, channel, assignment probability and effective discount. DoorDash logs the effective discount because caps change it ([KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf)). This logging is also what lets #1 run on real Delever data.
  - Then shrink the venue's estimate toward similar venues: τ̃ = w·τ̂ + (1−w)·μ. In the demo, μ comes from a simulated network, and it must be labelled as simulated.
  - Shown before "Ishga tushir" in the brief, and on the dashboard and MCP.
- **Why it beats the alternatives.**
  - Single-venue tests are underpowered. Lewis & Rao's 25 large ad experiments had median ROI CIs wider than 100 pp ([QJE](https://ideas.repec.org/a/oup/qjecon/v130y2015i4p1941-1973.html)).
  - At 2,000 guests the MDE is 5.84 pp with a 10% control and 4.45 pp with a 20% control (computed).
  - CUPAC gives cheap extra variance reduction ([Etsy](https://www.etsy.com/codeascraft/reducing-experiment-duration-with-predicted-control-variates)), and shrinkage separates real winners from lucky draws ([Azevedo et al.](https://www.aeaweb.org/doi/10.1257/pandp.20191003)).
  - Single-merchant tools hit data minimums; Klaviyo's predictions need ≥500 customers and 180 days ([Klaviyo](https://help.klaviyo.com/hc/en-us/articles/360020919731)). Delever's network is the structural answer, and nobody outside it can copy it.
- **Demo line.** "Your venue has 2,000 guests. On its own, it can only see a lift above 5.8 points. With a 20% control, CUPAC and what similar Delever venues have already learned, the interval shrinks from ±A to ±B." (Fill in A and B from the run; the network is simulated in the demo.)

**Why this is one story, not a feature list.** All three upgrade one thing Delever already runs: the sleeping-guest trigger with a promo code. #2 decides who and when, #1 proves the decision beats the trigger before money is spent, and #3 proves it after money is spent, even at a small venue, by drawing on Delever's network. The demo is one flow: the brief picks overdue persuadable guests → the Proof tab replays against Delever's trigger → the card says what the holdout can prove → one tap → Delever sends.

## 3. Do NOT build

| Thing | Why not |
|---|---|
| Own loyalty, cashback, points, referral codes (including VIP referral codes, listed in NOTES as idea) | Competes with Delever, which sells loyalty, cashback and referral ([delever.uz](https://delever.uz)). Refill decides who gets them. |
| Own ordering bot, web store, kiosk, AI ordering | Competes with Delever's Telegram bot, site, app and ACP. |
| Own mailing tool, segment builder, RFM, trigger engine | Competes with Delever's marketing module. Refill only sets trigger parameters and guest lists. |
| Own CRM or guest-profile UI; own promo-code engine | Competes. Read guests from Delever and create codes through Delever MCP write tools behind the approval gate. |
| Aggregator integrations (Yandex Eats, Uzum Tezkor) | Competes; Delever already integrates aggregators. |
| More delivery channels (own SMS gateway, call center) | Delever has SMS, push and a call center. Keep Refill's SMS and AI-call clients as experiment arms and do no further channel work. |
| Review platform or review sentiment (NOTES idea) | Scatters the product, depends on unknown data, and costs 4–6 h. |
| Generic chatbot features | Generic AI. The agent already exists, and the jury will discount it. |
| Second-order ladder as a new mechanic (NOTES idea) | The mechanic is Delever loyalty. At most, it becomes one more arm in the planner. |
| Weather/football triggers, voice brief, margin-aware dish (NOTES ideas) | Off the who/what/when/proof path. They need an external API or dish cost data that was not found. The voice brief is tempting given your speech background, but it is still off the path. |
| Basket-drop signal (NOTES idea) | On the path but associational. Add it as a feature only after #1 can test it. |
| EconML or causal forests; switching production to DML | Install risk on 8 GB Windows (numba, shap) ([econml](https://pypi.org/project/econml/)). DML belongs at Level 6; a numpy X-learner is enough for a comparison. |
| lifetimes, btyd, obp, pycausalimpact, tfcausalimpact, pymc-marketing + CausalPy together | lifetimes is archived; btyd needs Python <3.10; obp is unmaintained (sdist only); pycausalimpact is dead ([PyPI](https://pypi.org/project/pycausalimpact/)); tfcausalimpact needs ~375 MB of TensorFlow ([PyPI](https://pypi.org/project/tfcausalimpact/)); CausalPy pins pymc<6, which conflicts with pymc-marketing ([PyPI](https://pypi.org/project/CausalPy/)). |
| Surrogate index, Cox models, mSPRT, VW bandits (this weekend) | Small visible gain for the demo. The surrogate index needs 90 days of data, and Cox models overlap with #2 and are associational. |

## 4. Pitch numbers

1. **Same or better lift for 28% of the cost.** DoorDash's per-user discount depth beat uniform discounting: lift 2.56% vs 2.21% at a cost index of 28 vs 100. Targeting alone kept the same lift at a cost index of 55. *What it means for Refill:* most of a uniform promo budget buys no extra orders, and that is the money Refill recovers. [KDD'25](https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf). **Company primary** (paper read in full).
2. **A median gap of 62–115 pp between observational and RCT lift, across 663 Facebook experiments.** *What it means:* attributed-revenue dashboards can't tell an owner whether a promo worked, but a holdout can. [Gordon, Moakler & Zettelmeyer](https://arxiv.org/abs/2201.07055v2). **Peer-reviewed.**
3. **Badly targeted retention outreach raised churn from 6% to 10% in a 65k-customer RCT.** *What it means:* "who" must be chosen by uplift, not by churn risk. [Ascarza et al. 2016](https://business.columbia.edu/insights/chazen-global-insights/some-customers-are-best-left-alone), [Ascarza 2018](https://www.ama.org/press-releases/eva-ascarza-receives-2023-weitz-winer-odell-award-for-retention-futility/). **Peer-reviewed.**
4. **Deeper discounts reduced established customers' future purchases** in three field experiments. *What it means:* depth has to be set per guest, with a long-term guard. [Anderson & Simester 2004](https://www.kellogg.northwestern.edu/faculty/anderson_e/htm/personalpage_files/Papers/Long_Run_Effects_of_Promotion_Depth_on_New_versus_Established_Customers.pdf). **Peer-reviewed** (catalog retail, not restaurants).
5. **About 85% of first-time restaurant guests never return** (~1M guests, hundreds of restaurants). *What it means:* this is the size of the problem. [Bloom Intelligence](https://bloomintelligence.com/blog/first-time-restaurant-guests-return-rate/). **Vendor claim.** Delever's homepage states the same 85% with no source ([delever.uz](https://delever.uz)), so cite Bloom.

**Don't use:**
- Bain's "5% retention → 25–95% profit": the source says ">25%", for financial services only, and contains no "95%" ([Bain](https://www.media.bain.com/Images/BB_Prescription_cutting_costs.pdf)).
- "Acquisition costs 5–25x more": HBR hedges it and cites no study ([HBR](https://hbr.org/2014/10/the-value-of-keeping-the-right-customers)).
- Toast's "loyalty members return 4x": the members self-selected; use it only as an example of the attribution trap ([Toast](https://pos.toasttab.com/blog/data/restaurant-loyalty-program-return-rate), snippet).
- "70% never return": it can't be traced to primary data ([Marqii](https://blog.marqii.com/the-guest-acquisition-imperative/)).
- Uber's "$100M off, no change": an ad-fraud story, not a retention result ([The Customer](https://thecustomer.net/how-uber-learned-it-had-a-huge-ad-fraud-problem/)).
- Nielsen's "59% of promotions don't break even": only with its CPG scope stated ([POPSOP](https://popsop.com/nielsen-has-proved-ineffectiveness-of-most-trade-promotions-in-fmcg)).

## 5. Local facts that change the build

- **PP-265 (15 Jul 2026, in force 1 Nov 2026).**
  - What it requires: written or electronic consent for advertising SMS; a ban on advertising calls and notifications over "telecommunication networks" from 18:00 to 09:00; bulk senders registered in the State Register of Personal Data Databases ([lex.uz](https://lex.uz/docs/8329412)).
  - Open question: news coverage frames the rule as covering mobile networks ([Kun.uz](https://kun.uz/en/news/2026/07/16/government-sets-new-limits-on-mobile-advertising-and-strengthens-consumer-protections-21572b)), but the text's wording is broader. Whether Telegram bot and push messages count is unresolved.
  - Gap in the repo: Refill's ARCHITECTURE.md treats push and Telegram as default channels and applies the 09:00–18:00 rule only to SMS and calls.
  - Safe default: apply quiet hours to every promo channel and optimize send time inside 09:00–18:00 (a send around 16:00–17:45 for dinner). Keep order-status messages free of offers.
  - This is a legal reading, not legal advice.
- **Aggregators are now two players.** Wolt stopped orders on 5 Mar 2026 ([Kun.uz](https://kun.uz/en/news/2026/02/25/wolt-announces-exit-from-uzbekistan-market)). The market is effectively Yandex Eats, which absorbed Express24's assets ([Kun.uz](https://kun.uz/en/news/2024/10/25/yandex-uzbekistan-expands-with-acquisition-of-express24-assets-plans-to-build-unified-food-delivery-platform)), and Uzum Tezkor; both are designated dominant ([2024](https://kun.uz/en/news/2024/10/26/uzbekistans-food-delivery-market-deemed-monopolized-by-yandex-eats-and-express24), [2025](https://kun.uz/en/news/2025/04/02/uzum-tezkor-named-dominant-digital-platform-in-delivery-market)). delever.uz still lists Wolt, so don't show Wolt as a source in the demo.
- **Commission figures, only as sourced.** Delever's CEO says aggregators take 30–35% and own channels cost 17–18%, or 13% in some cases ([The-Tech.media, Oct 2024](https://the-tech.media/articles/delever-uz-startap-kotoryj-zanimaetsya-dostavkoj-edy-v-uzbekistane-i-kazahstane)); Delever is an interested party. A 2022 column puts the average at 20% ([Spot.uz](https://www.spot.uz/ru/2022/05/19/broniboy/), old). At Level 5, the commission saved on an own-channel order must be a per-venue setting, not a hard-coded 30%.
- **Ramadan 2027 is expected around 8 Feb – 8 Mar**, with Eid around 9 Mar, then Navruz on 21–22 Mar. The official Uzbek date is not yet published ([HalalTrip](https://www.halaltrip.com/prayer-tools/prayer-times/uzbekistan/tashkent/ramadan), snippet; [OfficeHolidays](https://www.officeholidays.com/countries/uzbekistan/2027)). Iftar falls inside the quiet window, so iftar offers must go out before 18:00. Holiday spikes also inflate naive "it worked" readings, which is one more argument for holdouts.
- **Venues are small.** In Oct 2024 Delever handled about 10,000 orders/day across ~400 venues ([The-Tech.media](https://the-tech.media/articles/delever-uz-startap-kotoryj-zanimaetsya-dostavkoj-edy-v-uzbekistane-i-kazahstane)), roughly 25 per venue per day. That is my inference and is not confirmed at 1,400 venues. It makes the network prior in #3 necessary, not optional.

## 6. Open questions for Fakhriddin

1. **Does Delever log every trigger or campaign send per guest (who, when, which code, which channel)? Was any holdout ever used? Do aggregator orders carry a stable guest ID?**
   - Why it changes the build: the answer decides whether the replay (#1) and the wasted-discount detector run on real history or only on the simulator, and whether the rhythm gate (#2) can cover aggregator guests.
2. **Can Refill create per-guest promo codes and segments, and trigger sends, through Delever MCP write tools?**
   - Why it changes the build: the answer decides whether the demo is a closed loop (approve in Telegram → Delever sends → redemptions flow back) or stays dry-run.
3. **What is Delever's legal reading of PP-265 for Telegram bot and push messages, and is consent stored per guest and per channel?**
   - Why it changes the build: the answer sets the default channels, the quiet-hours rule, and the consent-field mapping in the adapter.

## 7. Sources

Snippet-level or unverified items are marked as the notes mark them.

**Platforms and industry papers**
1. DoorDash, "Causal Machine Learning for Promotions", KDD 2025 workshop: https://causal-machine-learning.github.io/kdd2025-workshop/papers/16.pdf
2. Du, Lee & Ghaffarizadeh (Uber), PMLR v104, 2019: https://proceedings.mlr.press/v104/du19a/du19a.pdf
3. Uber Tarot, multiple knapsack, May 2026: https://www.uber.com/au/en/blog/solving-multiple-knapsack/
4. Meituan real-time coupon allocation, arXiv 2406.05987: https://arxiv.org/abs/2406.05987
5. Lyft incentives, WSDM 2022 (snippet): https://unpaywall.org/10.1145%2F3488560.3510018
6. DoorDash Ads, ghost ads (snippet): https://advertising.doordash.com/en-au/resources/measuring-incrementality-with-ghost-ads-at-doordash
7. Starbucks Q1 FY2025 transcript: https://s203.q4cdn.com/326826266/files/doc_financials/2025/q1/SBUX_Q1_2025_Corrected_Transcript.pdf

**Methods and libraries**
8. Dudík, Langford & Li, doubly robust OPE: https://arxiv.org/abs/1103.4601
9. Künzel et al., X-learner: https://arxiv.org/abs/1706.03461
10. Fader, Hardie & Lee 2005, BG/NBD: http://www.brucehardie.com/papers/018/fader_et_al_mksc_05.pdf
11. Etsy, CUPAC (via search summary): https://www.etsy.com/codeascraft/reducing-experiment-duration-with-predicted-control-variates
12. Azevedo et al. 2019, empirical Bayes for A/B tests: https://www.aeaweb.org/doi/10.1257/pandp.20191003
13. Athey, Chetty, Imbens & Kang, surrogate index: https://arxiv.org/abs/1603.09326
14. Lewis & Rao, QJE 2015: https://ideas.repec.org/a/oup/qjecon/v130y2015i4p1941-1973.html
15. Library status: lifetimes https://github.com/CamDavidsonPilon/lifetimes · btyd https://pypi.org/project/btyd/ · obp https://pypi.org/project/obp/ · pycausalimpact https://pypi.org/project/pycausalimpact/ · tfcausalimpact https://pypi.org/project/tfcausalimpact/ · pymc-marketing https://pypi.org/project/pymc-marketing/ · CausalPy https://pypi.org/project/CausalPy/ · econml https://pypi.org/project/econml/
16. MDE figures: two-proportion power formula computed in the research notes (methods.md, Q3); assumptions: 8% baseline, α=0.05 two-sided, 80% power.

**Restaurant marketing vendors**
17. Paytronix, "Your campaign results might be lying to you" (2017): https://www.paytronix.com/blog/your-campaign-results-might-be-lying-to-you
18. Braze, AI decisioning for QSR churn: https://www.braze.com/resources/articles/ai-decisioning-qsr-churn.md
19. Klaviyo Global Holdout Groups: https://www.klaviyo.com/product/whats-new/global-holdout-groups
20. Klaviyo predictive analytics requirements: https://help.klaviyo.com/hc/en-us/articles/360020919731
21. Thanx, reduce discount dependency: https://thanx.com/reduce-discount-dependency

**Pitch evidence**
22. Gordon, Moakler & Zettelmeyer, "Close Enough?" (2023): https://arxiv.org/abs/2201.07055v2
23. Ascarza, Iyengar & Schleicher 2016 (Columbia summary): https://business.columbia.edu/insights/chazen-global-insights/some-customers-are-best-left-alone
24. Ascarza 2018, "Retention Futility": https://doi.org/10.1509/jmr.16.0163 · AMA award notice: https://www.ama.org/press-releases/eva-ascarza-receives-2023-weitz-winer-odell-award-for-retention-futility/
25. Anderson & Simester 2004: https://www.kellogg.northwestern.edu/faculty/anderson_e/htm/personalpage_files/Papers/Long_Run_Effects_of_Promotion_Depth_on_New_versus_Established_Customers.pdf
26. Bloom Intelligence, first-time guest return rate (vendor): https://bloomintelligence.com/blog/first-time-restaurant-guests-return-rate/
27. "Don't use" provenance: Bain https://www.media.bain.com/Images/BB_Prescription_cutting_costs.pdf · HBR https://hbr.org/2014/10/the-value-of-keeping-the-right-customers · Toast (snippet) https://pos.toasttab.com/blog/data/restaurant-loyalty-program-return-rate · Marqii https://blog.marqii.com/the-guest-acquisition-imperative/ · The Customer https://thecustomer.net/how-uber-learned-it-had-a-huge-ad-fraud-problem/ · POPSOP https://popsop.com/nielsen-has-proved-ineffectiveness-of-most-trade-promotions-in-fmcg

**Uzbekistan and Delever**
28. delever.uz (features, 1,400+ venues, unsourced "85%" claim): https://delever.uz
29. PP-265, 15 Jul 2026: https://lex.uz/docs/8329412 (English: https://www.lex.uz/en/docs/8329412)
30. Kun.uz on PP-265: https://kun.uz/en/news/2026/07/16/government-sets-new-limits-on-mobile-advertising-and-strengthens-consumer-protections-21572b
31. Wolt exit: https://kun.uz/en/news/2026/02/25/wolt-announces-exit-from-uzbekistan-market
32. Yandex acquires Express24 assets: https://kun.uz/en/news/2024/10/25/yandex-uzbekistan-expands-with-acquisition-of-express24-assets-plans-to-build-unified-food-delivery-platform
33. Dominance rulings: https://kun.uz/en/news/2024/10/26/uzbekistans-food-delivery-market-deemed-monopolized-by-yandex-eats-and-express24 · https://kun.uz/en/news/2025/04/02/uzum-tezkor-named-dominant-digital-platform-in-delivery-market
34. Delever CEO interview, Oct 2024 (commissions, orders/day): https://the-tech.media/articles/delever-uz-startap-kotoryj-zanimaetsya-dostavkoj-edy-v-uzbekistane-i-kazahstane
35. Broniboy column, 2022 (old): https://www.spot.uz/ru/2022/05/19/broniboy/
36. Ramadan 2027 (snippet): https://www.halaltrip.com/prayer-tools/prayer-times/uzbekistan/tashkent/ramadan · Holidays 2027: https://www.officeholidays.com/countries/uzbekistan/2027

**Repo files (what Refill already has)**
37. D:/All codes/0_to_1_hack/docs/ARCHITECTURE.md · D:/All codes/0_to_1_hack/refill/README.md · D:/All codes/0_to_1_hack/refill/NOTES.md
