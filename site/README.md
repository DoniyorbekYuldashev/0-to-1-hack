# Qayt site: public walkthrough and gateway

The public face of the Qayt demo. One page walks a judge or a restaurant owner through the whole win-back process in
about three minutes, in Uzbek, Russian or English:

| Step | What the visitor sees |
|---|---|
| 1 Problem | why guests quietly stop ordering and what that costs |
| 2 Data and analysis | lapsed guests, rhythm segments, control group, uplift with confidence interval |
| 3 SMS | real per-guest texts with promo codes, segment count and cost; stamped "demo: shown, not sent" |
| 4 AI interview call | the browser voice demo in Interview mode (microphone, or keyboard only) |
| 5 Manager report | why guests left, problems ranked by money at risk, live interviews appearing as they finish |
| 6 Proof | control-group numbers and simulator true-reason recovery; simulated vs real clearly marked |

Plus a "Request a pilot" form, a private `/admin` page with counts and self-hosted page-view analytics.

The site process is also the **only public entry**: a read-only gateway in front of the Qayt dashboard (`/dashboard`,
`/winback`, `/api/*` GETs) and the voice demo (`/demo`, `/demo/ws`). The SMS service is never reachable from the web.

## Run the whole thing locally

```powershell
cd site; uv run qayt-site stack
```

Open http://localhost:8703/. The command starts its own isolated copy of everything (data in `site/var/stack/`,
ports 8710-8712, all dry-run), generates simulator data and runs the funnel once on first start, then serves the
gateway. `Ctrl+C` stops everything. `--fresh` starts over with new data. It does not touch `qayt/var` or a Qayt you
already run on 8700.

Only the gateway, against services you already run on 8700/8701/8702:

```powershell
cd site; uv run qayt-site serve
```

Settings: copy `.env.example` to `.env` (git-ignored). Set `SITE_ADMIN_TOKEN` to open http://localhost:8703/admin.

## Public mode (default)

- The voice demo refuses to start unless the call service reports dry-run; Qayt, SMS and call run with dry-run forced.
- The gateway forwards only GET pages and read-only APIs. Approvals, funnel runs, tool calls, `/internal/*`, `/mcp`
  and the call service's contract endpoints return 404 or 405.
- Per-IP limits: demo calls per hour, one call at a time per IP, a total cap, a time and audio budget per call, API
  requests per minute, pilot sign-ups per hour. Optional demo access code (`SITE_DEMO_CODE`).
- No phone numbers: the pilot form takes a Telegram username or email and rejects anything phone-like.

## Privacy and analytics

- Pilot requests go to `SITE_DB` (SQLite) only: never to logs or git. Logs say "pilot request stored", no contents.
- Page views store path, referrer host, language and a daily salted hash of IP and browser. Salts older than two days
  are deleted, so visitors can't be followed across days and raw IPs are never stored. No cookies for tracking, no
  third-party scripts. Bots are counted apart.
- `/admin` (token from `.env`, signed cookie): pilot requests, CSV download, visitors per day, pages, referrers,
  demo calls, services' dry-run state. `/admin/stats.json` with `Authorization: Bearer <token>`.
- `SITE_PUBLIC_STATS=1` opens `/stats` with counts only (no contacts), if judges should check them without a token.

## Tests

```powershell
cd site; uv run pytest -q
```

## Deploy

See `../deploy/README.md` (Docker Compose + Caddy with automatic HTTPS on your own server).
