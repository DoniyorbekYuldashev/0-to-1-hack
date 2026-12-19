# Refill site: public walkthrough and gateway

The public face of the Refill demo. One page walks a judge or a restaurant owner through quiet-hours offers in about
three minutes, in Uzbek, Russian or English:

| Step | What the visitor sees |
|---|---|
| 1 Problem | idle kitchen hours, blanket discounts paid to guests who'd order anyway, nothing measured |
| 2 Analysis | per-branch hourly forecast before/after vs kitchen capacity, the quiet slot, discount-sensitivity tiers |
| 3 Offers | real per-guest push / Telegram / SMS texts with promo codes; stamped "demo: shown, not sent" |
| 4 Results | vs the local and the 5% global control: incremental orders, margin after discounts, cannibalization, guardrail; win-back SMS by segment |
| 5 Proof | measured vs the simulator's hidden true uplift; link to `/proof` (real-data validation); simulated vs real table |

Plus a "Request a pilot" form, a private `/admin` page with counts and self-hosted page-view analytics.

The site process is also the **only public entry**: a read-only gateway in front of the Refill dashboard (`/dashboard`,
`/quiet`, `/winback`, `/proof`, `/api/*` GETs). The SMS service is never reachable from the web. The voice demo and
the call service were removed from the site in the Mindbox pivot (`outreach_call/` stays in the repo, unused).

## Run the whole thing locally

```powershell
cd site; uv run refill-site stack
```

Open http://localhost:8703/. The command starts its own isolated copy of everything (data in `site/var/stack/`,
ports 8710-8711, all dry-run), generates simulator data and runs the quiet-hours and win-back campaigns once on
first start, then serves the
gateway. `Ctrl+C` stops everything. `--fresh` starts over with new data. It does not touch `refill/var` or a Refill you
already run on 8700.

Only the gateway, against services you already run on 8700/8701:

```powershell
cd site; uv run refill-site serve
```

Settings: copy `.env.example` to `.env` (git-ignored). Set `SITE_ADMIN_TOKEN` to open http://localhost:8703/admin.

## Public mode (default)

- Refill and SMS run with dry-run forced; offers are shown on the page, never sent from it.
- The gateway forwards only GET pages and read-only APIs. Approvals, quiet-hours and win-back runs, tool calls,
  `/internal/*` and `/mcp` return 404 or 405.
- Per-IP limits: API requests per minute (including `/p/offers`), pilot sign-ups per hour, events per minute.
- No phone numbers: the pilot form takes a Telegram username or email and rejects anything phone-like.

## Privacy and analytics

- Pilot requests go to `SITE_DB` (SQLite) only: never to logs or git. Logs say "pilot request stored", no contents.
- Page views store path, referrer host, language and a daily salted hash of IP and browser. Salts older than two days
  are deleted, so visitors can't be followed across days and raw IPs are never stored. No cookies for tracking, no
  third-party scripts. Bots are counted apart.
- `/admin` (token from `.env`, signed cookie): pilot requests, CSV download, visitors per day, pages, referrers,
  dashboard opens, services' dry-run state. `/admin/stats.json` with `Authorization: Bearer <token>`.
- `SITE_PUBLIC_STATS=1` opens `/stats` with counts only (no contacts), if judges should check them without a token.

## Tests

```powershell
cd site; uv run pytest -q
```

## Deploy

See `../deploy/README.md` (Docker Compose + Caddy with automatic HTTPS on your own server).
