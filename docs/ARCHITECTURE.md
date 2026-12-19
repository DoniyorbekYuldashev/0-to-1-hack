# Refill: architecture and team rules

Refill is an AI growth agent for restaurants on Delever (hackathon task "Возвращаемость покупателей").
It forecasts quiet hours, scores guests (chance to return with and without an offer), plans a retention
budget with expected profit, never discounts below the owner's margin, keeps a control group to measure the
real effect, and sends a morning brief in Telegram with one-tap approval.

## Folders and owners (one writer per folder)

| Folder | Owner session | What it is |
|---|---|---|
| `refill/` | Refill core | Data model, simulator, analytics, agent harness, skills, Refill MCP server, Delever adapter, Telegram bot, dashboard, push/Telegram outreach channels |
| `outreach_sms/` | SMS outreach | SMS channel (Eskiz / PlayMobile), implements the outreach contract |
| `outreach_call/` | AI call outreach | Outbound AI call channel (Uzbek/Russian voice), implements the outreach contract |
| `docs/` | Coordinator session only | This file and `outreach-contract.md`. Others read, never edit; propose changes in your own folder's `NOTES.md` |

Each folder is its own Python project (`pyproject.toml`, managed with `uv`). They are merged on the morning of 2026-12-19.

## Data flow

```
Delever MCP (https://mcp.delever.uz/mcp, Bearer API key) --data--> refill adapter --> our data model (DuckDB)
                                                                            |
                                    analytics (forecast, guests, uplift, budget, experiments)
                                                                            |
                                        Refill tools --> agent harness (Claude) + skills
                                            |                       |
                                     Refill MCP server         Telegram bot + dashboard
                                   (Claude/ChatGPT/Delever        (owner approves)
                                    AI manager call it)                 |
                                                         outreach channels (push, telegram, sms, call)
```

## Hard rules for every session

- Hackathon: all code is new, written from 2026-12-18 18:00. No old code from other projects. No Suhbo code, no `stt-api.suhbo.uz`, no Suhbo branding.
- Git: do NOT commit, push, switch branches or rewrite history. The user commits himself ("commit and push").
- Secrets: never ask for, print or write keys. The user types them into `.env` himself. Ship a `.env.example` with names only.
- Personal data: guests are pseudonymous IDs (`guest_ref`). No phone numbers in code, fixtures, logs, DB or repo. Phone numbers are fetched at send time from a contact resolver and dropped right after sending; logs show masked form (`+998 90 *** ** 67`).
- Law (Uzbekistan, since 2026-11-01): advertising SMS and calls need the guest's consent and are banned 18:00-09:00 Asia/Tashkent. Push and Telegram bot messages to guests who started the bot are the default channels.
- Every outreach send defaults to `dry_run=True` until the user turns it off.
- Time zone everywhere: `Asia/Tashkent`. Money: UZS (so'm), integers.
- Windows 11 laptop, 8 GB RAM, Python 3.12 via `py`, `uv` installed. No GPU.
