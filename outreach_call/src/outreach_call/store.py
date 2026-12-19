"""SQLite store: call results (idempotency by request_id), contact history (frequency cap) and opt-outs.

No phone numbers are stored here, ever.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    request_id    TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL,
    guest_ref     TEXT NOT NULL,
    state         TEXT NOT NULL,          -- queued | dialing | done (internal)
    status        TEXT NOT NULL,          -- contract status
    dry_run       INTEGER NOT NULL,
    slot_at       REAL NOT NULL,          -- unix time the call is / was placed
    provider_ref  TEXT,
    result        TEXT NOT NULL,
    request       TEXT NOT NULL DEFAULT '{}',
    transcript    TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS calls_guest ON calls (restaurant_id, guest_ref, slot_at);
CREATE INDEX IF NOT EXISTS calls_due ON calls (state, slot_at);
CREATE TABLE IF NOT EXISTS optouts (
    guest_ref     TEXT NOT NULL,
    dry_run       INTEGER NOT NULL,       -- 1: said in a simulated / demo call, does not block real calls
    restaurant_id TEXT,
    at            TEXT NOT NULL,
    source        TEXT NOT NULL,
    PRIMARY KEY (guest_ref, dry_run)
);
"""

# Contract statuses that mean the guest's phone actually rang (or is about to).
CONTACTED = ("queued", "sent", "answered", "no_answer", "completed")


@dataclass
class Row:
    request_id: str
    restaurant_id: str
    guest_ref: str
    state: str
    dry_run: bool
    slot_at: float
    result: dict
    request: dict = field(default_factory=dict)
    transcript: list = field(default_factory=list)


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(_SCHEMA)
            self._db.commit()

    # ---- calls ----

    def get(self, request_id: str) -> Row | None:
        rows = self._query("SELECT * FROM calls WHERE request_id = ?", (request_id,))
        return self._row(rows[0]) if rows else None

    def save(
        self,
        result: dict,
        *,
        restaurant_id: str,
        guest_ref: str,
        slot_at: float,
        state: str = "done",
        request: dict | None = None,
        transcript: list | None = None,
    ) -> None:
        with self._lock:
            self._db.execute(
                """
                INSERT INTO calls (request_id, restaurant_id, guest_ref, state, status, dry_run, slot_at,
                                   provider_ref, result, request, transcript)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (request_id) DO UPDATE SET
                    state = excluded.state, status = excluded.status, dry_run = excluded.dry_run,
                    slot_at = excluded.slot_at, provider_ref = excluded.provider_ref, result = excluded.result,
                    request = CASE WHEN excluded.request = '{}' THEN calls.request ELSE excluded.request END,
                    transcript = CASE WHEN excluded.transcript = '[]' THEN calls.transcript
                                      ELSE excluded.transcript END
                """,
                (
                    result["request_id"],
                    restaurant_id,
                    guest_ref,
                    state,
                    result["status"],
                    int(bool(result["dry_run"])),
                    slot_at,
                    result.get("provider_ref"),
                    json.dumps(result, ensure_ascii=False),
                    json.dumps(request or {}, ensure_ascii=False),
                    json.dumps(transcript or [], ensure_ascii=False),
                ),
            )
            self._db.commit()

    def claim(self, request_id: str) -> bool:
        """queued -> dialing, atomically. False if someone else already took it."""
        with self._lock:
            cursor = self._db.execute(
                "UPDATE calls SET state = 'dialing' WHERE request_id = ? AND state = 'queued'", (request_id,)
            )
            self._db.commit()
            return cursor.rowcount == 1

    def due(self, now_ts: float) -> list[str]:
        rows = self._query(
            "SELECT request_id FROM calls WHERE state = 'queued' AND slot_at <= ? ORDER BY slot_at", (now_ts,)
        )
        return [r["request_id"] for r in rows]

    def queued_for_guest(self, guest_ref: str) -> list[Row]:
        rows = self._query("SELECT * FROM calls WHERE guest_ref = ? AND state = 'queued'", (guest_ref,))
        return [self._row(r) for r in rows]

    def in_progress(self) -> list[Row]:
        return [self._row(r) for r in self._query("SELECT * FROM calls WHERE state = 'dialing'", ())]

    def find_by_ref(self, provider_ref: str) -> Row | None:
        rows = self._query("SELECT * FROM calls WHERE provider_ref = ?", (provider_ref,))
        return self._row(rows[0]) if rows else None

    def count_contacts(
        self,
        restaurant_id: str,
        guest_ref: str,
        *,
        since: float,
        until: float,
        exclude: str,
        include_dry_run: bool,
    ) -> int:
        """Calls to this guest from this restaurant in [since, until]. Live checks ignore dry runs."""
        marks = ",".join("?" for _ in CONTACTED)
        sql = (
            f"SELECT COUNT(*) AS n FROM calls WHERE restaurant_id = ? AND guest_ref = ? AND request_id != ? "
            f"AND slot_at BETWEEN ? AND ? AND status IN ({marks})"
        )
        params: list = [restaurant_id, guest_ref, exclude, since, until, *CONTACTED]
        if not include_dry_run:
            sql += " AND dry_run = 0"
        return self._query(sql, tuple(params))[0]["n"]

    # ---- opt-outs ----

    def opt_out(self, guest_ref: str, *, restaurant_id: str | None, dry_run: bool, at: str, source: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO optouts (guest_ref, dry_run, restaurant_id, at, source) VALUES (?, ?, ?, ?, ?)",
                (guest_ref, int(dry_run), restaurant_id, at, source),
            )
            self._db.commit()

    def is_opted_out(self, guest_ref: str, *, include_dry_run: bool) -> bool:
        sql = "SELECT 1 FROM optouts WHERE guest_ref = ?"
        if not include_dry_run:
            sql += " AND dry_run = 0"
        return bool(self._query(sql, (guest_ref,)))

    # ---- internals ----

    def _query(self, sql: str, params: tuple) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    @staticmethod
    def _row(r: sqlite3.Row) -> Row:
        return Row(
            request_id=r["request_id"],
            restaurant_id=r["restaurant_id"],
            guest_ref=r["guest_ref"],
            state=r["state"],
            dry_run=bool(r["dry_run"]),
            slot_at=r["slot_at"],
            result=json.loads(r["result"]),
            request=json.loads(r["request"]),
            transcript=json.loads(r["transcript"]),
        )
