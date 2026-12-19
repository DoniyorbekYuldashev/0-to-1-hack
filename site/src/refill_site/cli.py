"""refill-site serve  -> the gateway alone (upstreams from SITE_*_URL; in Docker: 8700/8701)
refill-site stack  -> the whole public demo on this computer, isolated from your normal dev run:
                    own data folder (site/var/stack), own ports (Refill 8710, SMS 8711), site on 8703.
                    On first start it runs one quiet-hours campaign and one win-back campaign (dry-run).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time

import httpx

from .config import PROJECT_DIR, ROOT, Settings


def _serve(settings: Settings) -> None:
    import uvicorn

    from .app import create_app

    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="info",
                proxy_headers=False, server_header=False)


def _healthy(url: str) -> bool:
    try:
        return httpx.get(url, timeout=1.5).status_code == 200
    except httpx.HTTPError:
        return False


def _stop(procs: dict[str, subprocess.Popen]) -> None:
    for p in procs.values():
        if p.poll() is not None:
            continue
        if sys.platform == "win32":  # uv starts python as a child: kill the whole tree
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


def stack(args) -> int:
    base = PROJECT_DIR / "var" / "stack"
    if args.fresh and base.exists():
        shutil.rmtree(base)
    for d in ("refill", "sms", "logs"):
        (base / d).mkdir(parents=True, exist_ok=True)
    pq, ps = args.port_base, args.port_base + 1
    q_url = f"http://127.0.0.1:{pq}"
    tok_file = base / "tokens.json"  # random local tokens, kept so a restarted piece still matches the others
    if not tok_file.exists():
        tok_file.write_text(json.dumps({"internal": secrets.token_hex(16), "owner": secrets.token_hex(16)}))
    tok = json.loads(tok_file.read_text())
    internal, owner = tok["internal"], tok["owner"]
    resolver = f"{q_url}/internal/resolve_contact?token={internal}"
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env.update({
        "PYTHONIOENCODING": "utf-8",
        # forced, whatever the folders' own .env files say
        "REFILL_DRY_RUN": "1", "SMS_DRY_RUN": "true",
        "REFILL_VAR_DIR": str(base / "refill"), "REFILL_SMS_URL": f"http://127.0.0.1:{ps}",
        "REFILL_INTERNAL_TOKEN": internal, "REFILL_OWNER_TOKEN": owner,
        "SMS_DB_PATH": str(base / "sms" / "sms.sqlite3"), "SMS_CONTACT_RESOLVER_URL": resolver,
    })
    if not (base / "refill" / "refill.duckdb").exists():
        print("Simulator data for the stack (once, ~20 s)...")
        subprocess.run(["uv", "run", "refill", "simulate"], cwd=ROOT / "refill", env=env, check=True,
                       stdout=subprocess.DEVNULL)
    specs = {
        "sms": (ROOT / "outreach_sms", ["uv", "run", "refill-sms", "serve", "--port", str(ps)], f"http://127.0.0.1:{ps}/health"),
        "refill": (ROOT / "refill", ["uv", "run", "refill", "web", "--port", str(pq)], f"{q_url}/api/health"),
    }
    procs: dict[str, subprocess.Popen] = {}
    try:
        for name, (cwd, cmd, health) in specs.items():
            if _healthy(health):
                print(f"  {name}: already running, reused")
                continue
            log = open(base / "logs" / f"{name}.log", "ab")  # noqa: SIM115 - closed with the process
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
            procs[name] = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                                           creationflags=flags)
            print(f"  {name}: {' '.join(cmd[2:])}  (log: site/var/stack/logs/{name}.log)")
        t0 = time.time()
        for name, (_, _, health) in specs.items():
            while not _healthy(health):
                if name in procs and procs[name].poll() is not None:
                    raise SystemExit(f"{name} exited (code {procs[name].returncode}); see site/var/stack/logs/{name}.log")
                if time.time() - t0 > 240:
                    raise SystemExit(f"{name} did not start within 240 s; see site/var/stack/logs/{name}.log")
                time.sleep(0.5)
            print(f"  {name}: up")
        hdr = {"x-owner-token": owner}
        if not httpx.get(f"{q_url}/api/quiet", timeout=60).json().get("results"):
            print("Running one quiet-hours campaign (tomorrow, dry-run, ~20 s)...")
            httpx.post(f"{q_url}/api/quiet/run", json={"params": {"day": "tomorrow"}}, headers=hdr,
                       timeout=600).raise_for_status()
        if not httpx.get(f"{q_url}/api/winback/report", timeout=60).json().get("run_id"):
            print("Running the win-back campaign once (dry-run, ~15 s)...")
            httpx.post(f"{q_url}/api/winback/run", json={}, headers=hdr, timeout=600).raise_for_status()
        s = Settings.from_env()
        s.refill_url, s.sms_url = q_url, f"http://127.0.0.1:{ps}"
        s.campaigns_db = str(base / "refill" / "campaigns.sqlite3")
        s.port = args.port
        print(f"\n  Walkthrough:  http://localhost:{s.port}/\n  Admin:        http://localhost:{s.port}/admin"
              f"{'' if s.admin_token else '  (set SITE_ADMIN_TOKEN in site/.env to enable)'}\n  Ctrl+C stops everything.\n")
        _serve(s)
    finally:
        _stop(procs)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="refill-site")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="run the walkthrough + read-only gateway")
    sv.add_argument("--host")
    sv.add_argument("--port", type=int)
    st = sub.add_parser("stack", help="run the whole public demo locally (own data, ports 8710-8711 + 8703)")
    st.add_argument("--port", type=int, default=8703)
    st.add_argument("--port-base", type=int, default=8710)
    st.add_argument("--fresh", action="store_true", help="delete site/var/stack first (new simulator data)")
    args = ap.parse_args(argv)
    if args.cmd == "serve":
        s = Settings.from_env()
        if args.host:
            s.host = args.host
        if args.port:
            s.port = args.port
        _serve(s)
        return 0
    return stack(args)


if __name__ == "__main__":
    raise SystemExit(main())
