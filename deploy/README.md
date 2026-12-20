# Deploy Refill on your own server (refill.uz)

One command on an Ubuntu server gives you:

- `https://refill.uz/app/`: **the manager's app**: today's actions, the seven scenarios, campaigns with control
  groups, the Claude agent chat, settings. It runs on the simulated network (invented restaurants and guests).
- `https://refill.uz/`: the guided walkthrough, the read-only dashboard, the "Request a pilot" form, `/admin`.
- The Telegram bot (morning brief, plan → approve, chat), if you add a bot token.

**Server size:** 2 CPU, **4 GB RAM** or more, 15 GB free disk. The first start of the app builds the simulated
network (420k orders) and needs about 2 GB of RAM for 3-5 minutes.
The call service and the voice demo were removed in the Mindbox pivot (`outreach_call/` stays in the repo, unused).

```
visitor ──HTTPS──> Caddy :443 (automatic Let's Encrypt certificate; www.refill.uz redirects to refill.uz)
                     │
                     ├──> app :8720 ── /app/, /api/app/* (manager's app, agent chat, Telegram bot)
                     │
                     └──> site gateway :8703 ── walkthrough, pilot form, analytics, /admin
                              │  (read-only allow-list, per-IP limits)
                              ├──> Refill dashboard + campaigns :8700   (only process that opens DuckDB)
                              └──  SMS service :8701    (dry-run; not reachable from the web at all)
```

Every block below says **where** it runs:

- **[PC PowerShell]**: on your Windows laptop, in PowerShell.
- **[server SSH]**: on the server, after `ssh` (step 2).

Replace `203.0.113.10` with your server's IP everywhere.

## What is forced off on this deploy

| Rule | How |
|---|---|
| SMS and Refill outreach are dry-run | `REFILL_DRY_RUN=1`, `SMS_DRY_RUN=true` are set in `docker-compose.yml` for every app container and override `.env` |
| Nothing can be triggered from the web | the site gateway forwards only GET pages and Refill's read-only `/api/*`; never `POST` (approvals, quiet-hours and win-back runs), `/internal/*`, `/mcp`, or the SMS service. The app's "Approve" only marks a campaign approved and prepares the send list (dry run) |
| Claude costs stay capped | the app's chat: 20 questions per visitor per hour, 400 per day for everyone (`REFILL_CHAT_PER_HOUR`, `REFILL_CHAT_PER_DAY`); campaign planning: 30 per hour per visitor |
| Nothing paid is reachable from the web | the walkthrough reads stored campaign runs only; per-IP limits: 120 API requests per minute, pilot sign-ups per hour |
| No phone numbers | the pilot form takes a Telegram username or email only and rejects phone numbers; offer texts are re-checked |
| Secrets | only in `deploy/.env` on the server (never in git, never in the image) |
| No third-party trackers | visits are counted by the site itself; raw IPs are not stored (daily salted hash) |

**Server behind NAT, or shared with other projects?** (no public IP on its own network card, or ports 80/443 not
yours) Skip steps 1-6 and use [Shared server mode](#shared-server-mode-behind-nat-tailscale-funnel) below.

## 1. DNS: point refill.uz to the server

In the DNS panel of refill.uz (at your registrar, Ahost) add two records:

| Type | Name | Value | TTL |
|---|---|---|---|
| A | `@` (the domain itself) | `203.0.113.10` | 300 |
| A | `www` | `203.0.113.10` | 300 |

Delete any other A or AAAA record for `@` or `www` (a registrar's parking page, for example).

If the domain is on Cloudflare, set the record to **DNS only** (grey cloud), so Caddy can get the certificate.
After a few minutes check it:

**[PC PowerShell]**

```powershell
Resolve-DnsName refill.uz -Type A; Resolve-DnsName www.refill.uz -Type A
```

Both answers must show your server's IP. Do not go on to step 6 before they do.

## 2. Connect to the server

**[PC PowerShell]**

```powershell
ssh root@203.0.113.10
```

(Use your own user name instead of `root` if you have one.) Check the size first:

**[server SSH]**

```bash
nproc && free -h && df -h /
```

You need 4 GB in the `Mem: total` column (or 2 GB of RAM plus swap, see below) and 15 GB free on `/`.
With less than 4 GB of RAM, add 4 GB of swap once:

**[server SSH]**

```bash
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 3. Install Docker (Ubuntu 22.04 or 24.04)

**[server SSH]** (copy the whole block)

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
```

Log out (`exit`) and connect again (step 2), so the `docker` group applies. Then check:

**[server SSH]**

```bash
docker run --rm hello-world && docker compose version
```

Open the web ports. If `sudo ufw status` says `inactive`, skip this. If it is active, keep SSH open first:

**[server SSH]**

```bash
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw allow 443/udp
```

Ports 80 and 443 must be free. This must print nothing (if it shows nginx or apache, stop that service first):

**[server SSH]**

```bash
sudo ss -ltnp | grep -E ':(80|443) '
```

Your cloud provider may also have a firewall in its web panel: allow TCP 80, TCP 443 and UDP 443 there too.

## 4. Get the code

**[server SSH]**

```bash
cd ~ && git clone https://github.com/DoniyorbekYuldashev/0-to-1-hack.git refill && cd refill/deploy
```

## 5. Create `deploy/.env`

**[server SSH]**

```bash
cp .env.example .env && openssl rand -hex 24 && openssl rand -hex 24 && openssl rand -hex 24 && openssl rand -hex 24 && openssl rand -hex 24
```

That printed five random strings. Open the file and fill it in yourself:

**[server SSH]**

```bash
nano .env
```

| Name | Value |
|---|---|
| `REFILL_DOMAIN` | already `refill.uz` (no `https://`) |
| `ANTHROPIC_API_KEY` | your Claude API key: the same one as in `refill/.env` on the laptop, or a new one from platform.claude.com → API keys. Type it in yourself. Empty = the chat answers from the data without AI; the app still works |
| `TELEGRAM_BOT_TOKEN` | optional: your bot's token from @BotFather. Then stop the bot on the laptop: one token, one place |
| `SITE_ADMIN_TOKEN` | random string 1 (your password for `/admin`) |
| `SITE_SECRET` | random string 2 |
| `REFILL_INTERNAL_TOKEN` | random string 3 |
| `REFILL_OWNER_TOKEN` | random string 4 |

Everything else can stay as it is. Save with `Ctrl+O`, `Enter`, exit with `Ctrl+X`. Check the file is not world-readable:

**[server SSH]**

```bash
chmod 600 .env
```

## 6. Start

**[server SSH]** (first build takes 5-10 minutes; the image is about 1.5 GB)

```bash
docker compose up -d --build
```

On the first start the Refill container generates the simulator data (~30 s) and runs the win-back funnel once
(~20 s, dry-run); the app container builds the simulated network (3-5 min). Watch the app:

**[server SSH]**

```bash
docker compose logs -f app
```

Wait for `[app] network ready` and then `Uvicorn running on http://0.0.0.0:8720`, then press `Ctrl+C`.
And the walkthrough:

**[server SSH]**

```bash
docker compose logs -f refill
```

Wait for `[refill] funnel done`, then press `Ctrl+C` (the services keep running). Check everything is up:

**[server SSH]**

```bash
docker compose ps
```

`refill`, `site` and `app` should say `healthy` (the app after its first build). Check the certificate:

**[server SSH]**

```bash
docker compose logs caddy | grep -iE "certificate obtained|error"
```

Then from the laptop:

**[PC PowerShell]**

```powershell
curl.exe -sI https://refill.uz/app/; curl.exe -s https://refill.uz/api/app/me
```

`HTTP/2 200` and a JSON line with `"restaurant": "Demo Burger (simulated)"` mean it is live. Open
`https://refill.uz/app/` in the browser: Today, Scenarios, Campaigns, Chat (ask "Nega mehmonlar ketyapti?"),
Settings. `https://refill.uz/` is the walkthrough.

Private counts: `https://refill.uz/admin` → paste `SITE_ADMIN_TOKEN`. It shows pilot requests (with a CSV
download), visitors per day, page views, dashboard opens and the services' dry-run state.

## 7. Everyday commands

All **[server SSH]**, from `~/refill/deploy`:

| What | Command |
|---|---|
| Logs of one service | `docker compose logs -f --tail 100 app` (or `site`, `refill`, `sms`, `caddy`) |
| Pilot requests from the app | `docker compose exec app cat /data/app/pilot_requests.jsonl` |
| Build the app's simulated network again | `docker compose stop app && docker compose run --rm app /app/deploy/app-entrypoint.sh rebuild && docker compose start app` |
| Restart everything | `docker compose restart` |
| Stop | `docker compose down` (data stays in the volumes) |
| Run the funnel again | `docker compose exec refill /app/deploy/refill-entrypoint.sh run-funnel` |
| Back up all data | `./backup.sh` (archives in `deploy/backups/`; they contain pilot contacts, keep them on the server) |
| Pilot requests as CSV | `/admin` → "Download pilot requests (CSV)" |

## 8. Update to the latest code

After the new code is pushed to GitHub:

**[server SSH]**

```bash
cd ~/refill/deploy && chmod +x update.sh rollback.sh backup.sh && ./update.sh
```

`update.sh` saves the running image as `refill-demo:prev`, pulls, rebuilds and restarts. Data volumes are kept.

## 9. Roll back

If the new version misbehaves:

**[server SSH]**

```bash
cd ~/refill/deploy && ./rollback.sh
```

It switches the containers back to the image that ran before the last update (one step back). It prints the
previous commit; to put the code folder there as well: `git checkout <that commit>`; return later with
`git checkout main && ./update.sh`.

Start from scratch (deletes all demo data, pilot requests and analytics; make a backup first):
`docker compose down -v && docker compose up -d --build`.

## Shared server mode (behind NAT, Tailscale Funnel)

For a server that has no ports 80/443 of its own (it sits behind NAT, or other projects use it). Only the manager's
app runs, plus a small router on `127.0.0.1:8780`. Nothing listens on a public address. Tailscale Funnel gives it
a public HTTPS address `https://<machine>.<tailnet>.ts.net:8443/app/`, with no DNS or router changes. Memory caps:
app 3 GB, router 128 MB.

1. Code: step 4 above.
2. `.env` **[server SSH]**, from `~/refill/deploy`:

   ```bash
   cp .env.example .env && printf '\nCOMPOSE_FILE=docker-compose.yml:docker-compose.shared.yml\n' >> .env && chmod 600 .env && nano .env
   ```

   Fill in `ANTHROPIC_API_KEY` yourself. Set `REFILL_CHAT_PER_HOUR=60`: if Funnel does not pass on the visitor
   address, everyone shares one hourly limit. `REFILL_CHAT_PER_DAY` stays the cost cap. The `SITE_*` and token
   lines are not used in this mode.
3. Start **[server SSH]**: `docker compose up -d --build`, then `docker compose logs -f app` until
   `Uvicorn running on http://0.0.0.0:8720`. Check it locally: `curl -s http://127.0.0.1:8780/api/app/me`.
4. Publish **[server SSH]**: `sudo tailscale funnel --bg --https=8443 http://127.0.0.1:8780`. If it prints a
   login.tailscale.com link, open it and allow Funnel for this machine, then run the command again.
   `tailscale funnel status` shows the public address. Port 8443 leaves an existing `tailscale serve` on 443
   untouched.
5. Optional: put that address in `.env` as `REFILL_PUBLIC_URL=https://...:8443`, then `docker compose up -d app`.
   The Telegram bot's "open in app" button uses it.
6. Your own domain through Cloudflare Tunnel. The domain's nameservers must point to Cloudflare. In Cloudflare, go
   to Zero Trust → Networks → Tunnels and create a tunnel. Copy its token: the long `eyJ...` string from the install
   command. Don't run that command: Refill's tunnel runs in its own container, so other tunnels on the server are
   left alone. In `.env`, set `COMPOSE_PROFILES=cloudflare` and `CLOUDFLARE_TUNNEL_TOKEN=<token>`, then run
   `docker compose up -d tunnel`. In the tunnel's public hostnames, add `refill.uz` and `www.refill.uz` with the
   service HTTP `localhost:8780`.

Stop publishing: `sudo tailscale funnel --https=8443 off`. Every other command in section 7 works the same:
`COMPOSE_FILE` in `.env` makes `docker compose`, `update.sh`, `rollback.sh` and `backup.sh` use both files.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Browser says the certificate is invalid / Caddy logs `challenge failed` | DNS does not point to the server yet (step 1), Cloudflare proxy is on (use DNS only), or ports 80/443 are closed (step 3) |
| Step 3 shows no offers | the campaigns have not run yet: wait for `[refill] funnel done` or run them (section 7) |
| Walkthrough shows a whole room as one visitor and returns 429 | a room shares one IP: raise `SITE_API_PER_MIN` in `.env`, then `docker compose up -d site` |
| `docker compose up` says `set REFILL_DOMAIN` | `.env` is missing or `REFILL_DOMAIN` is empty (step 5) |
| Telegram bot answers twice or not at all | the same `TELEGRAM_BOT_TOKEN` runs on the laptop too; run it in one place only |
| Server runs out of memory | the stack needs about 1.5 GB RAM; add swap: `sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile` |

## Files

| File | What |
|---|---|
| `docker-compose.yml` | the stack: refill, sms, site (sharing one network namespace) and Caddy |
| `Caddyfile` | HTTPS for `REFILL_DOMAIN`, security headers, everything to the site gateway |
| `Dockerfile` | one image with the four Python projects, each with its own locked environment |
| `Dockerfile.dockerignore` | keeps `.env` files, local data and caches out of the image |
| `refill-entrypoint.sh` | first-start data generation, quiet-hours and win-back runs; the only DuckDB writer |
| `.env.example` | names of all settings; copy to `.env` on the server |
| `update.sh`, `rollback.sh`, `backup.sh` | update with one-step rollback, data backup |
