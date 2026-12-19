"""Win-back state in SQLite (var/winback.sqlite3), separate from DuckDB on purpose:
the dashboard and the call-result webhook can write insights while another process owns the DuckDB file.

No phone numbers here, ever: guests are guest_ref only, quotes are scrubbed by the call service and again here.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path

from ..config import TZ, VAR_DIR, env

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    campaign_id TEXT NOT NULL,
    params      TEXT NOT NULL,
    summary     TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS guests (
    run_id      TEXT NOT NULL,
    guest_ref   TEXT NOT NULL,
    data        TEXT NOT NULL,          -- JSON: segment, arms, results, simulated outcomes
    PRIMARY KEY (run_id, guest_ref)
);
CREATE TABLE IF NOT EXISTS insights (
    insight_id  TEXT PRIMARY KEY,
    run_id      TEXT,                   -- NULL for live calls (voice demo / real calls) outside a funnel run
    guest_ref   TEXT NOT NULL,
    request_id  TEXT,
    campaign_id TEXT,
    origin      TEXT NOT NULL,          -- funnel | live
    received_at TEXT NOT NULL,
    insight     TEXT NOT NULL,          -- JSON insight object (contract v1.2)
    true_reason TEXT                    -- simulator only: the hidden truth, for the proof
);
CREATE INDEX IF NOT EXISTS insights_run ON insights (run_id);
CREATE UNIQUE INDEX IF NOT EXISTS insights_req ON insights (request_id);
CREATE TABLE IF NOT EXISTS fixes (
    fix_id      TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    reason      TEXT NOT NULL,
    data        TEXT NOT NULL           -- JSON: note, arms, texts, send results, simulated returns
);
"""

_PHONE = re.compile(r"\+?\d[\d\s\-().]{5,}\d")
_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")
_lock = threading.RLock()
_conns: dict[str, sqlite3.Connection] = {}


def db_file() -> Path:
    p = env("QAYT_WINBACK_DB")
    if p:
        return Path(p)
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    return VAR_DIR / "winback.sqlite3"


def _con() -> sqlite3.Connection:
    path = str(db_file())
    with _lock:
        con = _conns.get(path)
        if con is None:
            con = sqlite3.connect(path, check_same_thread=False, timeout=10)
            con.row_factory = sqlite3.Row
            con.executescript(_SCHEMA)
            con.commit()
            _conns[path] = con
        return con


def close() -> None:
    with _lock:
        for c in _conns.values():
            c.close()
        _conns.clear()


def scrub(text: str | None) -> str:
    """Mask anything phone-like in free text: 9+ digits (Uzbek local 9, with 998 12), never ISO dates."""
    if not text:
        return ""

    def mask(m: re.Match) -> str:
        d = re.sub(r"\D", "", m.group())
        if len(d) < 9 or re.fullmatch(r"\d{4}-\d{2}-\d{2}", m.group().strip()):
            return m.group()
        return f"+{d[:3]} {d[3:5]} *** ** {d[-2:]}" if d.startswith("998") else f"{d[:2]} *** ** {d[-2:]}"

    return _PHONE.sub(mask, text)


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def save_run(run_id: str, campaign_id: str, params: dict, summary: dict, guests: list[dict]) -> None:
    con = _con()
    with _lock:
        con.execute("DELETE FROM guests WHERE run_id = ?", (run_id,))
        con.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?)",
                    (run_id, now_iso(), campaign_id, json.dumps(params, default=str),
                     json.dumps(summary, ensure_ascii=False, default=str)))
        con.executemany("INSERT INTO guests VALUES (?, ?, ?)",
                        [(run_id, g["guest_ref"], json.dumps(g, ensure_ascii=False, default=str)) for g in guests])
        con.commit()


def latest_run() -> dict | None:
    rows = _con().execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT 1").fetchall()
    if not rows:
        return None
    r = rows[0]
    return {"run_id": r["run_id"], "created_at": r["created_at"], "campaign_id": r["campaign_id"],
            "params": json.loads(r["params"]), "summary": json.loads(r["summary"])}


def run_guests(run_id: str) -> list[dict]:
    rows = _con().execute("SELECT data FROM guests WHERE run_id = ?", (run_id,)).fetchall()
    return [json.loads(r["data"]) for r in rows]


def clean_insight(ins: dict) -> dict:
    """Keep only contract fields; scrub free text; cap the quote."""
    details = ins.get("details") if isinstance(ins.get("details"), dict) else {}
    date = str(details.get("approx_date") or "")
    clean = {k: (scrub(str(details[k]))[:80] if details.get(k) not in (None, "") else None)
             for k in ("dish", "branch", "note")}
    clean["approx_date"] = date[:10] if _DATE.match(date[:10]) or _DATE.match(date[:7]) else None
    out = {
        "reason": ins.get("reason") or "other",
        "details": clean,
        "sentiment": ins.get("sentiment") if ins.get("sentiment") in ("negative", "neutral", "positive") else "neutral",
        "summary": scrub(str(ins.get("summary") or ""))[:240],
        "quote": scrub(str(ins.get("quote") or ""))[:160],
        "wants_callback": ins.get("wants_callback") if isinstance(ins.get("wants_callback"), bool) else None,
        "language": ins.get("language"),
        "source": ins.get("source") or "unknown",
        "model": ins.get("model"),
        "confidence": ins.get("confidence"),
    }
    # optional grounding fields from the call service (track A); old insights simply lack them
    if isinstance(ins.get("quote_verified"), bool):
        out["quote_verified"] = ins["quote_verified"]
    if isinstance(ins.get("needs_check"), bool):
        out["needs_check"] = ins["needs_check"]
    if isinstance(ins.get("keyword_reason"), str) and ins["keyword_reason"]:
        out["keyword_reason"] = ins["keyword_reason"][:40]
    return out


def add_insight(insight: dict, *, guest_ref: str, origin: str, run_id: str | None = None,
                request_id: str | None = None, campaign_id: str | None = None,
                true_reason: str | None = None) -> str:
    con = _con()
    iid = "in_" + uuid.uuid4().hex[:12]
    with _lock:
        if request_id:
            con.execute("DELETE FROM insights WHERE request_id = ?", (request_id,))
        con.execute("INSERT INTO insights VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (iid, run_id, guest_ref, request_id, campaign_id, origin, now_iso(),
                     json.dumps(clean_insight(insight), ensure_ascii=False), true_reason))
        con.commit()
    return iid


def clear_run_insights(run_id: str) -> None:
    con = _con()
    with _lock:
        con.execute("DELETE FROM insights WHERE run_id = ?", (run_id,))
        con.commit()


def insights(run_id: str | None = None, include_live: bool = True) -> list[dict]:
    q = "SELECT * FROM insights WHERE "
    params: list = []
    conds = []
    if run_id:
        conds.append("run_id = ?")
        params.append(run_id)
    if include_live:
        conds.append("origin = 'live'")
    q += " OR ".join(conds) if conds else "1=1"
    rows = _con().execute(q + " ORDER BY received_at", params).fetchall()
    return [{"insight_id": r["insight_id"], "run_id": r["run_id"], "guest_ref": r["guest_ref"],
             "request_id": r["request_id"], "campaign_id": r["campaign_id"], "origin": r["origin"],
             "received_at": r["received_at"], "true_reason": r["true_reason"], **json.loads(r["insight"])}
            for r in rows]


def save_fix(fix_id: str, reason: str, data: dict) -> None:
    con = _con()
    with _lock:
        con.execute("INSERT OR REPLACE INTO fixes VALUES (?, ?, ?, ?)",
                    (fix_id, now_iso(), reason, json.dumps(data, ensure_ascii=False, default=str)))
        con.commit()


def fixes() -> list[dict]:
    rows = _con().execute("SELECT * FROM fixes ORDER BY created_at DESC").fetchall()
    return [{"fix_id": r["fix_id"], "created_at": r["created_at"], "reason": r["reason"], **json.loads(r["data"])}
            for r in rows]
