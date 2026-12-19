# Refill: AI growth agent for restaurants on Delever

Refill ("come back" in Uzbek) helps a restaurant bring guests back and fill quiet kitchen hours without wasting
discounts. Every morning it sends the owner a brief in Uzbek: today's forecast, quiet and peak hours, which
sleeping guests to bring back, with what offer and channel, the expected *extra* returns vs a control group,
the profit after discounts, and one button to launch. Nothing reaches a guest until the owner approves.

Works fully on simulated data today; switches to real Delever data when the MCP key arrives (see NOTES.md).

## Quick start (Windows 11, Python 3.12, uv)

```powershell
cd refill
uv sync
uv run refill simulate          # 12 months of demo data (18k guests, ~180k orders) + trains models, ~10 s
uv run refill brief --no-llm    # morning brief in the console, with [1] Ishga tushir [2] O'zgartir [3] Yo'q
```

Outreach is **dry-run** by default (`REFILL_DRY_RUN=1`): launches are logged, nothing is sent.

## Commands

| What | Command |
|---|---|
| Generate demo data and train | `uv run refill simulate` |
| Morning brief (console) | `uv run refill brief` (`--no-llm` numbers only, `--budget 2000000`, `--goal vip_at_risk`, `--no-prompt`) |
| Plan: bring back N guests | `uv run refill plan --n 50` |
| Plan: spend a budget | `uv run refill plan --budget 1000000` |
| Forecast and quiet slots | `uv run refill forecast --days 2` |
| Ask the agent | `uv run refill ask "nega SMS tanladingiz?"` |
| Telegram bot | `uv run refill bot` (console version if `TELEGRAM_BOT_TOKEN` is empty) |
| Dashboard + REST + MCP | `uv run refill web` → http://127.0.0.1:8700 (MCP at `/mcp`) |
| Everything in one process | `uv run refill serve` (dashboard + REST + MCP + Telegram bot) |
| MCP server (stdio, for Claude Desktop) | `uv run refill mcp` |
| MCP server (HTTP, standalone) | `uv run refill mcp --transport http --port 8710` |
| Approve / reject a pending action | `uv run refill approve a_1234567890` (`--reject`) |
| Model quality vs simulator truth | `uv run refill eval` |
| **Proof on real randomized data** (held-out Qini, replay, MDE card; see `VALIDATION.md`) | `uv run refill validate` (`--download` first time, `--quick` ~1 min); dashboard `/proof` |
| Bring your own data (CSV/Parquet + column mapping) | `uv run refill import-data --mapping refill/adapters/byod_mapping.example.json --check` |
| Agent eval: 15 owner questions (uz/ru) | `uv run refill agent-eval` (offline), `--live` with Claude credentials |
| Retrain | `uv run refill train` |
| **Quiet-hours offers** (forecast vs capacity → quiet slot → discount-sensitive guests → offers vs local + 5% global control) | `uv run refill quiet` (`--plan-only`, `--day today`; see `../DEMO.md`) |
| **Win-back** (lapsed by rhythm → SMS with a unique promo code vs control) | `uv run refill winback` |
| SMS service + dashboard (`/quiet`, `/winback`, `/proof`) | `uv run refill up` |
| Tests | `uv run pytest` (~1 min, own temp database) |
| Delever: list tools, propose mapping | `uv run refill delever-discover` |
| Delever: pull data | `uv run refill delever-sync` (then `REFILL_SOURCE=delever`) |
| CSV export instead of MCP | `uv run python -m refill.adapters.csv <folder>` (then `REFILL_SOURCE=csv`) |

**One process owns the database.** DuckDB allows one writer per file. While `refill web`/`refill serve` runs, use
the dashboard, the bot or MCP; the stdio MCP server forwards its calls to the running web server automatically.
Stop the server before `refill simulate` or `refill train`.

## Settings (`refill/.env`)

Copy `.env.example` to `.env` and fill in what you need. Never commit `.env`.

- **Claude (agent answers, LLM commentary in the brief):** run `ant auth login` in your own terminal
  (browser sign-in to the Claude Console; no key to copy), or set `ANTHROPIC_API_KEY`. Model: `claude-opus-5-5`.
  Without it, the analytics, brief, dashboard, bot buttons and MCP all still work; questions get a short
  rule-based answer.
- **Telegram:** `TELEGRAM_BOT_TOKEN` from @BotFather. Send `/start` to the bot: the first chat becomes the owner
  (or set `TELEGRAM_OWNER_CHAT_ID`). Brief time: `REFILL_BRIEF_TIME=09:00` (Asia/Tashkent).
- **Delever:** `DELEVER_MCP_KEY` (Bearer), `DELEVER_MCP_URL` (default `https://mcp.delever.uz/mcp`).
- **Outreach services:** `REFILL_SMS_URL` (8701) from `../outreach_sms`. The call service (`../outreach_call`, 8702)
  is kept in the repo but **unused** since the Mindbox pivot: no AI calls are made from any flow.
  `REFILL_INTERNAL_TOKEN` protects the contact resolver they call. `REFILL_DRY_RUN=0` turns real sending on.

## Claude Desktop (MCP)

```json
{
  "mcpServers": {
    "refill": {
      "command": "uv",
      "args": ["--directory", "D:\\All codes\\0_to_1_hack\\refill", "run", "refill", "mcp"]
    }
  }
}
```

Tools: forecast and quiet slots, guest segments, campaign planner, explain a guest, campaign results vs control,
"Refill earned you", Thompson-sampling test split, peak shaving, Growth vs CFO debate, morning brief, skills
(playbooks), guardrails. Two write tools (`request_campaign_launch`, `request_capacity_override`) only create a
pending approval.

## How it works (short)

```
Delever MCP / CSV / simulator ─► DuckDB ─► analytics ─────────────► tools ─► agent (Claude) ─► Telegram / console
                                   │       forecast (LightGBM)        │        manual tool loop     dashboard
                                   │       capacity + quiet slots     │        approval gate        MCP (stdio/HTTP)
                                   │       uplift (S-learner)         │                             REST
                                   │       planner, experiments       │
                                   └───────── approvals ◄──────────── owner ─► outreach (push, Telegram, SMS 8701)
```

- **Forecast:** hourly orders per branch, 7 days ahead, Uzbek holidays, Ramadan and iftar hour; ~10% daily WAPE.
- **Capacity:** learned from history (97.5th percentile of delivered orders/hour), owner can override.
- **Uplift:** who returns *because* of an offer, per discount and channel, learned from past randomized
  campaigns; recovers the simulator's hidden true uplift (tested).
- **Planner:** profit = extra returns × margin − discounts given to guests who'd come anyway − channel cost;
  margin floor, max discount, daily cap, at most 2 messages and 1 SMS per guest per 7 days across campaigns,
  sends only 09:00–18:00 with consent, push → Telegram → SMS cascade.
- **Quiet hours:** per branch, tomorrow's hourly forecast vs kitchen capacity → the quiet 2–3 h slot → guests whose
  habits fit the slot and who are discount-sensitive (uplift tiers high/medium/none) → a time-limited discount or
  free dish under the margin floor and budget; a branch at capacity and stop-listed dishes are never pushed.
- **Honest measurement (Mindbox-style):** a fixed 5% global control ("Refill earned you" counter), a local control
  per campaign (50/50 under 2,000 eligible, else 90/10, auto-off once proven), the margin guardrail on every report,
  incremental orders, margin after discounts and cannibalization; older reports: net effect vs control with bootstrap CI; for old campaigns without control,
  the wasted discount on guests who would have come anyway.

Personal data: guests are pseudonymous ids; phone numbers are fetched at send time from the resolver and never
stored or logged unmasked.
