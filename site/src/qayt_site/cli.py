"""qayt-site serve  -> the gateway alone (upstreams from SITE_*_URL; in Docker: 8700/8701/8702)
qayt-site stack  -> the whole public demo on this computer, isolated from your normal dev run:
                    own data folder (site/var/stack), own ports (Qayt 8710, SMS 8711, call 8712), site on 8703.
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
    for d in ("qayt", "sms", "call", "logs"):
        (base / d).mkdir(parents=True, exist_ok=True)
    pq, ps, pc = args.port_base, args.port_base + 1, args.port_base + 2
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
        "QAYT_DRY_RUN": "1", "SMS_DRY_RUN": "true", "CALL_DRY_RUN": "true", "CALL_TELEPHONY": "none",
        "QAYT_VAR_DIR": str(base / "qayt"), "QAYT_SMS_URL": f"http://127.0.0.1:{ps}",
        "QAYT_CALL_URL": f"http://127.0.0.1:{pc}", "QAYT_INTERNAL_TOKEN": internal, "QAYT_OWNER_TOKEN": owner,
        "SMS_DB_PATH": str(base / "sms" / "sms.sqlite3"), "SMS_CONTACT_RESOLVER_URL": resolver,
        "CALL_DB_PATH": str(base / "call" / "call.sqlite3"), "CALL_CONTACT_RESOLVER_URL": resolver,
        "CALL_RESULT_WEBHOOK_URL": f"{q_url}/internal/outreach_result", "CALL_QAYT_TOKEN": internal,
        "CALL_RESTAURANT_NAMES": json.dumps({"demo_lazzat": "Lazzat", "demo-restaurant": "Demo Osh"}),
    })
    if not (base / "qayt" / "qayt.duckdb").exists():
        print("Simulator data for the stack (once, ~20 s)...")
        subprocess.run(["uv", "run", "qayt", "simulate"], cwd=ROOT / "qayt", env=env, check=True,
                       stdout=subprocess.DEVNULL)
    specs = {
        "sms": (ROOT / "outreach_sms", ["uv", "run", "qayt-sms", "serve", "--port", str(ps)], f"http://127.0.0.1:{ps}/health"),
        "call": (ROOT / "outreach_call", ["uv", "run", "--extra", "free-tts", "qayt-call", "serve", "--port", str(pc),
                                          "--ignore-hours"], f"http://127.0.0.1:{pc}/health"),
        "qayt": (ROOT / "qayt", ["uv", "run", "qayt", "web", "--port", str(pq)], f"{q_url}/api/health"),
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
        report = httpx.get(f"{q_url}/api/winback/report", timeout=60).json()
        if not report.get("run_id"):
            print("Running the win-back funnel once (dry-run, ~15 s)...")
            r = httpx.post(f"{q_url}/api/winback/run", json={}, headers={"x-owner-token": owner}, timeout=600)
            r.raise_for_status()
        s = Settings.from_env()
        s.qayt_url, s.sms_url, s.call_url = q_url, f"http://127.0.0.1:{ps}", f"http://127.0.0.1:{pc}"
        s.winback_db = str(base / "qayt" / "winback.sqlite3")
        s.port = args.port
        print(f"\n  Walkthrough:  http://localhost:{s.port}/\n  Admin:        http://localhost:{s.port}/admin"
              f"{'' if s.admin_token else '  (set SITE_ADMIN_TOKEN in site/.env to enable)'}\n  Ctrl+C stops everything.\n")
        _serve(s)
    finally:
        _stop(procs)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="qayt-site")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="run the walkthrough + read-only gateway")
    sv.add_argument("--host")
    sv.add_argument("--port", type=int)
    st = sub.add_parser("stack", help="run the whole public demo locally (own data, ports 8710-8712 + 8703)")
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
