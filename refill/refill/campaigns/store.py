"""Campaign runs in SQLite (var/campaigns.sqlite3), separate from DuckDB on purpose: the dashboard, the bot and the
public site read it while another process owns the DuckDB file.

No phone numbers here, ever: guests are guest_ref only.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from ..config import TZ, VAR_DIR, env

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,          -- quiet_hours | winback | regulars
    created_at  TEXT NOT NULL,
    params      TEXT NOT NULL,
    summary     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS runs_kind ON runs (kind, created_at);
CREATE TABLE IF NOT EXISTS run_guests (
    run_id      TEXT NOT NULL,
    guest_ref   TEXT NOT NULL,
    arm         TEXT NOT NULL,          -- treated | control | global_control
    data        TEXT NOT NULL,          -- JSON: offer, channel, sensitivity, outcomes (simulated or matched)
    PRIMARY KEY (run_id, guest_ref)
);
CREATE TABLE IF NOT EXISTS contacts (
    run_id      TEXT NOT NULL,
    guest_ref   TEXT NOT NULL,
    kind        TEXT NOT NULL,
    channel     TEXT NOT NULL,
    sent_at     TEXT NOT NULL           -- campaign clock (simulated day in the demo), Asia/Tashkent
);
CREATE INDEX IF NOT EXISTS contacts_guest ON contacts (guest_ref, sent_at);
"""

_lock = threading.RLock()
_conns: dict[str, sqlite3.Connection] = {}


def db_file() -> Path:
    p = env("REFILL_CAMPAIGNS_DB")
    if p:
        return Path(p)
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    return VAR_DIR / "campaigns.sqlite3"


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


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def save_run(run_id: str, kind: str, params: dict, summary: dict, guests: list[dict]) -> None:
    """Insert or replace a run and its guest rows (a rerun with the same id replaces the old one)."""
    con = _con()
    with _lock:
        con.execute("DELETE FROM run_guests WHERE run_id = ?", (run_id,))
        con.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?)",
                    (run_id, kind, now_iso(), json.dumps(params, default=str),
                     json.dumps(summary, ensure_ascii=False, default=str)))
        con.executemany("INSERT INTO run_guests VALUES (?, ?, ?, ?)",
                        [(run_id, g["guest_ref"], g.get("arm", "treated"),
                          json.dumps(g, ensure_ascii=False, default=str)) for g in guests])
        con.commit()


def _run(r: sqlite3.Row) -> dict:
    return {"run_id": r["run_id"], "kind": r["kind"], "created_at": r["created_at"],
            "params": json.loads(r["params"]), "summary": json.loads(r["summary"])}


def latest(kind: str | None = None) -> dict | None:
    q, a = ("SELECT * FROM runs WHERE kind = ? ORDER BY created_at DESC LIMIT 1", (kind,)) if kind else \
           ("SELECT * FROM runs ORDER BY created_at DESC LIMIT 1", ())
    rows = _con().execute(q, a).fetchall()
    return _run(rows[0]) if rows else None


def runs(kind: str | None = None) -> list[dict]:
    q, a = ("SELECT * FROM runs WHERE kind = ? ORDER BY created_at", (kind,)) if kind else \
           ("SELECT * FROM runs ORDER BY created_at", ())
    return [_run(r) for r in _con().execute(q, a).fetchall()]


def get(run_id: str) -> dict | None:
    rows = _con().execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchall()
    return _run(rows[0]) if rows else None


def run_guests(run_id: str, arm: str | None = None) -> list[dict]:
    q, a = ("SELECT data FROM run_guests WHERE run_id = ? AND arm = ?", (run_id, arm)) if arm else \
           ("SELECT data FROM run_guests WHERE run_id = ?", (run_id,))
    return [json.loads(r["data"]) for r in _con().execute(q, a).fetchall()]


def record_contacts(run_id: str, kind: str, rows: list[tuple[str, str, str]]) -> None:
    """rows: (guest_ref, channel, sent_at ISO). A rerun of the same run replaces its contacts."""
    con = _con()
    with _lock:
        con.execute("DELETE FROM contacts WHERE run_id = ?", (run_id,))
        con.executemany("INSERT INTO contacts VALUES (?, ?, ?, ?, ?)",
                        [(run_id, g, kind, ch, at) for g, ch, at in rows])
        con.commit()


def contacts_between(start_iso: str, end_iso: str, exclude_run: str | None = None) -> list[dict]:
    q = "SELECT guest_ref, channel, kind, run_id, sent_at FROM contacts WHERE sent_at >= ? AND sent_at <= ?"
    a: list = [start_iso, end_iso]
    if exclude_run:
        q += " AND run_id != ?"
        a.append(exclude_run)
    return [dict(r) for r in _con().execute(q, a).fetchall()]


def delete_run(run_id: str) -> None:
    con = _con()
    with _lock:
        for t in ("runs", "run_guests", "contacts"):
            con.execute(f"DELETE FROM {t} WHERE run_id = ?", (run_id,))
        con.commit()
