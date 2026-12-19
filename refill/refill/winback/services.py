"""Start the sibling SMS service (8701) as a child process, with the env that wires it to Refill (contact resolver,
contract v1.1).

The call service (8702) spec stays for reference only: no Refill command starts it since the Mindbox pivot removed the
interview calls (../outreach_call is in the repo, unused).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import httpx

from ..config import PROJECT_DIR, env

ROOT = PROJECT_DIR.parent
REFILL_URL = "http://127.0.0.1:8700"


def specs(call_mode: str = "serve", ignore_hours: bool = False) -> dict[str, dict]:
    # free-tts: keyless Edge voices for the browser demo (Azure/ElevenLabs are used first when keys are in .env)
    call_cmd = ["uv", "run", "--extra", "free-tts", "refill-call", call_mode]
    if ignore_hours:
        call_cmd.append("--ignore-hours")
    return {
        "sms": {"cwd": ROOT / "outreach_sms", "cmd": ["uv", "run", "refill-sms", "serve"], "port": 8701},
        "call": {"cwd": ROOT / "outreach_call", "cmd": call_cmd, "port": 8702},
    }


def child_env() -> dict[str, str]:
    e = dict(os.environ)
    token = env("REFILL_INTERNAL_TOKEN")
    resolver = f"{REFILL_URL}/internal/resolve_contact" + (f"?token={token}" if token else "")
    e.setdefault("SMS_CONTACT_RESOLVER_URL", resolver)
    e.setdefault("CALL_CONTACT_RESOLVER_URL", resolver)
    e.setdefault("CALL_RESULT_WEBHOOK_URL", f"{REFILL_URL}/internal/outreach_result")
    if token:
        e.setdefault("CALL_REFILL_TOKEN", token)
    e.setdefault("CALL_RESTAURANT_NAMES", json.dumps({"demo_lazzat": "Lazzat", "demo-restaurant": "Demo Osh"}))
    e["PYTHONIOENCODING"] = "utf-8"
    e.pop("VIRTUAL_ENV", None)  # each project uses its own .venv
    return e


def healthy(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.5).status_code == 200
    except Exception:
        return False


def start(names=("sms",), *, call_mode: str = "serve", ignore_hours: bool = False, quiet: bool = True,
          wait_s: float = 120.0, log=print) -> dict[str, subprocess.Popen]:
    """Start the services that are not already up. Returns the processes this call started."""
    started: dict[str, subprocess.Popen] = {}
    sp = specs(call_mode, ignore_hours)
    for n in names:
        s = sp[n]
        if healthy(s["port"]):
            log(f"  {n}: already running on :{s['port']}")
            continue
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        out = subprocess.DEVNULL if quiet else None
        started[n] = subprocess.Popen(s["cmd"], cwd=s["cwd"], env=child_env(), stdout=out, stderr=out,
                                      creationflags=flags)
        log(f"  {n}: starting `{' '.join(s['cmd'])}` in {s['cwd'].name}/ (:{s['port']})")
    t0 = time.time()
    for n in started:
        while not healthy(sp[n]["port"]):
            if started[n].poll() is not None:
                raise RuntimeError(f"{n} service exited with code {started[n].returncode}")
            if time.time() - t0 > wait_s:
                raise RuntimeError(f"{n} service did not answer on :{sp[n]['port']} within {wait_s:.0f}s")
            time.sleep(0.5)
        log(f"  {n}: up")
    return started


def stop(procs: dict[str, subprocess.Popen]) -> None:
    for n, p in procs.items():
        if p.poll() is not None:
            continue
        if sys.platform == "win32":  # uv starts python as a child: kill the whole tree
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.terminate()
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()
