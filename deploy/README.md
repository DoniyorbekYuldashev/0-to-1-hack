# Deploy the Refill public demo on your own server

One command on an Ubuntu server gives you `https://<your subdomain>/` with the guided walkthrough, the read-only
dashboard (quiet hours, win-back, proof), the "Request a pilot" form and a private admin page with counts.
The call service and the voice demo were removed in the Mindbox pivot (`outreach_call/` stays in the repo, unused).

```
visitor ──HTTPS──> Caddy :443 (automatic Let's Encrypt certificate)
                     │
                     └──> site gateway :8703 ── walkthrough, pilot form, analytics, /admin
                              │  (read-only allow-list, per-IP limits)
                              ├──> Refill dashboard + campaigns :8700   (only process that opens DuckDB)
                              └──  SMS service :8701    (dry-run; not reachable from the web at all)
```

Every block below says **where** it runs:

- **[PC PowerShell]**: on your Windows laptop, in PowerShell.
- **[server SSH]**: on the server, after `ssh` (step 2).

Replace `refill.example.uz` with your subdomain and `203.0.113.10` with your server's IP everywhere.

## What is forced off on this deploy

| Rule | How |
|---|---|
| SMS and Refill outreach are dry-run | `REFILL_DRY_RUN=1`, `SMS_DRY_RUN=true` are set in `docker-compose.yml` for every app container and override `.env` |
| Nothing can be triggered from the web | the site gateway forwards only GET pages and Refill's read-only `/api/*`; never `POST` (approvals, quiet-hours and win-back runs), `/internal/*`, `/mcp`, or the SMS service |
| Nothing paid is reachable from the web | the walkthrough reads stored campaign runs only; per-IP limits: 120 API requests per minute, pilot sign-ups per hour |
| No phone numbers | the pilot form takes a Telegram username or email only and rejects phone numbers; offer texts are re-checked |
| Secrets | only in `deploy/.env` on the server (never in git, never in the image) |
| No third-party trackers | visits are counted by the site itself; raw IPs are not stored (daily salted hash) |

## 1. DNS: point the subdomain to the server

In your domain's DNS panel add one record:

| Type | Name | Value | TTL |
|---|---|---|---|
| A | `refill` (the part before your domain) | `203.0.113.10` | 300 |

If the domain is on Cloudflare, set the record to **DNS only** (grey cloud), so Caddy can get the certificate.
After a few minutes check it:

**[PC PowerShell]**

```powershell
Resolve-DnsName refill.example.uz -Type A
```

The answer must show your server's IP. Do not go on to step 6 before it does.

## 2. Connect to the server

**[PC PowerShell]**

```powershell
ssh root@203.0.113.10
```

(Use your own user name instead of `root` if you have one.)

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
| `REFILL_DOMAIN` | your subdomain, e.g. `refill.example.uz` (no `https://`) |
| `ANTHROPIC_API_KEY` | a Developer API key from the Claude Console (platform.claude.com → API keys). The laptop's `ant auth login` does not carry over to a server. Empty = rule-based agent answers; the demo still works |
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

On the first start the Refill container generates the simulator data (~30 s), then runs the win-back funnel once
(~20 s, dry-run). Watch it:

**[server SSH]**

```bash
docker compose logs -f refill
```

Wait for `[refill] funnel done`, then press `Ctrl+C` (the services keep running). Check everything is up:

**[server SSH]**

```bash
docker compose ps
```

`refill` and `site` should say `healthy` after a minute or two. Check the certificate:

**[server SSH]**

```bash
docker compose logs caddy | grep -iE "certificate obtained|error"
```

Then from the laptop:

**[PC PowerShell]**

```powershell
curl.exe -sI https://refill.example.uz/
```

`HTTP/1.1 200` (or `HTTP/2 200`) means it is live. Open `https://refill.example.uz/` in the browser and go through
the five steps (problem → analysis → offers → results → proof).

Private counts: `https://refill.example.uz/admin` → paste `SITE_ADMIN_TOKEN`. It shows pilot requests (with a CSV
download), visitors per day, page views, dashboard opens and the services' dry-run state.

## 7. Everyday commands

All **[server SSH]**, from `~/refill/deploy`:

| What | Command |
|---|---|
| Logs of one service | `docker compose logs -f --tail 100 site` (or `refill`, `sms`, `caddy`) |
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
