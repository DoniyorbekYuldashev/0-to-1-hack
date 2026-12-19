# Deploy the Qayt public demo on your own server

One command on an Ubuntu server gives you `https://<your subdomain>/` with the guided walkthrough, the read-only
dashboard, the voice demo (Interview mode), the "Request a pilot" form and a private admin page with counts.

```
visitor ──HTTPS──> Caddy :443 (automatic Let's Encrypt certificate)
                     │
                     └──> site gateway :8703 ── walkthrough, pilot form, analytics, /admin
                              │  (read-only allow-list, per-IP limits)
                              ├──> Qayt dashboard + funnel :8700   (only process that opens DuckDB)
                              ├──> call service :8702   (voice demo, dry-run, nothing dialed)
                              └──  SMS service :8701    (dry-run; not reachable from the web at all)
```

Every block below says **where** it runs:

- **[PC PowerShell]**: on your Windows laptop, in PowerShell.
- **[server SSH]**: on the server, after `ssh` (step 2).

Replace `qayt.example.uz` with your subdomain and `203.0.113.10` with your server's IP everywhere.

## What is forced off on this deploy

| Rule | How |
|---|---|
| SMS, calls and Qayt outreach are dry-run | `QAYT_DRY_RUN=1`, `SMS_DRY_RUN=true`, `CALL_DRY_RUN=true`, `CALL_TELEPHONY=none` are set in `docker-compose.yml` for every app container and override `.env` |
| Nothing can be triggered from the web | the site gateway forwards only GET pages and Qayt's read-only `/api/*`; never `POST` (approvals, funnel runs, "we fixed it" sends), `/internal/*`, `/mcp`, the call service's `/send` `/events` `/opt_out`, or the SMS service |
| The voice demo refuses to run if the call service is not in dry-run | checked by the gateway before every call (cached at most 15 s) |
| Paid APIs (Claude, speech) can't be drained | per-IP limits: 6 demo calls per hour, 1 at a time, 4 at once in total, 240 s per call, 25 MB of audio per call, 120 API requests per minute; optional demo access code (`SITE_DEMO_CODE`) |
| No phone numbers | the pilot form takes a Telegram username or email only and rejects phone numbers; SMS samples are re-checked |
| Secrets | only in `deploy/.env` on the server (never in git, never in the image) |
| No third-party trackers | visits are counted by the site itself; raw IPs are not stored (daily salted hash) |

## 1. DNS: point the subdomain to the server

In your domain's DNS panel add one record:

| Type | Name | Value | TTL |
|---|---|---|---|
| A | `qayt` (the part before your domain) | `203.0.113.10` | 300 |

If the domain is on Cloudflare, set the record to **DNS only** (grey cloud), so Caddy can get the certificate.
After a few minutes check it:

**[PC PowerShell]**

```powershell
Resolve-DnsName qayt.example.uz -Type A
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
cd ~ && git clone https://github.com/DoniyorbekYuldashev/0-to-1-hack.git qayt && cd qayt/deploy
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
| `QAYT_DOMAIN` | your subdomain, e.g. `qayt.example.uz` (no `https://`) |
| `ANTHROPIC_API_KEY` | a Developer API key from the Claude Console (platform.claude.com → API keys). The laptop's `ant auth login` does not carry over to a server. Empty = the offline keyword extractor; the demo still works |
| `SITE_ADMIN_TOKEN` | random string 1 (your password for `/admin`) |
| `SITE_SECRET` | random string 2 |
| `QAYT_INTERNAL_TOKEN` | random string 3 |
| `QAYT_OWNER_TOKEN` | random string 4 |
| `SITE_DEMO_CODE` | optional; random string 5 or a short word to give out in the pitch. Empty = open demo |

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

On the first start the Qayt container generates the simulator data (~30 s), then runs the win-back funnel once
(~20 s, dry-run). Watch it:

**[server SSH]**

```bash
docker compose logs -f qayt
```

Wait for `[qayt] funnel done`, then press `Ctrl+C` (the services keep running). Check everything is up:

**[server SSH]**

```bash
docker compose ps
```

`qayt` and `site` should say `healthy` after a minute or two. Check the certificate:

**[server SSH]**

```bash
docker compose logs caddy | grep -iE "certificate obtained|error"
```

Then from the laptop:

**[PC PowerShell]**

```powershell
curl.exe -sI https://qayt.example.uz/
```

`HTTP/1.1 200` (or `HTTP/2 200`) means it is live. Open `https://qayt.example.uz/` in the browser and go through
the six steps; in step 4 press **Call me** (allow the microphone, or pick **Keyboard only**).

Private counts: `https://qayt.example.uz/admin` → paste `SITE_ADMIN_TOKEN`. It shows pilot requests (with a CSV
download), visitors per day, page views, demo calls and the services' dry-run state.

## 7. Everyday commands

All **[server SSH]**, from `~/qayt/deploy`:

| What | Command |
|---|---|
| Logs of one service | `docker compose logs -f --tail 100 site` (or `qayt`, `call`, `sms`, `caddy`) |
| Restart everything | `docker compose restart` |
| Stop | `docker compose down` (data stays in the volumes) |
| Run the funnel again | `docker compose exec qayt /app/deploy/qayt-entrypoint.sh run-funnel` |
| Back up all data | `./backup.sh` (archives in `deploy/backups/`; they contain pilot contacts, keep them on the server) |
| Pilot requests as CSV | `/admin` → "Download pilot requests (CSV)" |

## 8. Update to the latest code

After the new code is pushed to GitHub:

**[server SSH]**

```bash
cd ~/qayt/deploy && chmod +x update.sh rollback.sh backup.sh && ./update.sh
```

`update.sh` saves the running image as `qayt-demo:prev`, pulls, rebuilds and restarts. Data volumes are kept.

## 9. Roll back

If the new version misbehaves:

**[server SSH]**

```bash
cd ~/qayt/deploy && ./rollback.sh
```

It switches the containers back to the image that ran before the last update (one step back). It prints the
previous commit; to put the code folder there as well: `git checkout <that commit>`; return later with
`git checkout main && ./update.sh`.

Start from scratch (deletes all demo data, pilot requests and analytics; make a backup first):
`docker compose down -v && docker compose up -d --build`.

## 10. Later: your own Uzbek Whisper STT

The voice demo uses the browser's speech recognition or the keyboard today (the server has no GPU). When your
Whisper service runs somewhere with a GPU, put its address in `.env` and restart the call service:

```
UZ_STT_URL=https://stt.your-domain.uz/transcribe
UZ_STT_TOKEN=<your token>
```

**[server SSH]**

```bash
docker compose up -d call
```

The call service then uses it first (`CALL_STT_PROVIDERS=own,elevenlabs,azure`). The request format is in
`outreach_call/tools/uz_stt_server.py`. Better voices: `AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION` or
`ELEVENLABS_API_KEY` (otherwise the free Edge voices are used).

## Troubleshooting

| Symptom | Fix |
|---|---|
| Browser says the certificate is invalid / Caddy logs `challenge failed` | DNS does not point to the server yet (step 1), Cloudflare proxy is on (use DNS only), or ports 80/443 are closed (step 3) |
| Microphone does not work in step 4 | the page must be opened over `https://`; allow the microphone in the browser; or pick **Keyboard only** |
| Step 4 says "voice demo is offline" | `docker compose logs call`; then `docker compose restart call` |
| Step 4 says "demo limit reached" | a whole room shares one IP: raise `SITE_CALLS_PER_HOUR` in `.env`, then `docker compose up -d site` |
| Step 3 shows no SMS | the funnel has not run yet: wait for `[qayt] funnel done` or run it (section 7) |
| Insight card says "keywords (offline)" | `ANTHROPIC_API_KEY` is empty or wrong; set it and run `docker compose up -d call qayt` |
| `docker compose up` says `set QAYT_DOMAIN` | `.env` is missing or `QAYT_DOMAIN` is empty (step 5) |
| Telegram bot answers twice or not at all | the same `TELEGRAM_BOT_TOKEN` runs on the laptop too; run it in one place only |
| Server runs out of memory | the stack needs about 1.5 GB RAM; add swap: `sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile` |

## Files

| File | What |
|---|---|
| `docker-compose.yml` | the stack: qayt, sms, call, site (sharing one network namespace) and Caddy |
| `Caddyfile` | HTTPS for `QAYT_DOMAIN`, security headers, everything to the site gateway |
| `Dockerfile` | one image with the four Python projects, each with its own locked environment |
| `Dockerfile.dockerignore` | keeps `.env` files, local data and caches out of the image |
| `qayt-entrypoint.sh` | first-start data generation and funnel run; the only DuckDB writer |
| `.env.example` | names of all settings; copy to `.env` on the server |
| `update.sh`, `rollback.sh`, `backup.sh` | update with one-step rollback, data backup |
