"""Append-only JSONL log of agent decisions, tool calls and approvals (var/agent_log.jsonl)."""
from __future__ import annotations

import json
import threading
from datetime import datetime

from ..config import TZ, VAR_DIR

_lock = threading.Lock()
LOG_FILE = VAR_DIR / "agent_log.jsonl"


def log_event(kind: str, data: dict) -> None:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"at": datetime.now(TZ).isoformat(timespec="seconds"), "kind": kind, **data},
                      ensure_ascii=False, default=str)
    with _lock, open(LOG_FILE, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def tail(n: int = 50) -> list[dict]:
    if not LOG_FILE.exists():
        return []
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-n:]
    return [json.loads(x) for x in lines]
