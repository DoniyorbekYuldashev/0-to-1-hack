"""SQLite state: results by request_id, the send queue and opt-outs. No phone numbers."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    request_id    TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL,
    guest_ref     TEXT NOT NULL,
    status        TEXT NOT NULL,
    dry_run       INTEGER NOT NULL,
    slot_at       REAL NOT NULL,
    claimed       INTEGER NOT NULL DEFAULT 0,
    provider_ref  TEXT,
    request       TEXT,
    result        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_guest ON messages (restaurant_id, guest_ref);
CREATE INDEX IF NOT EXISTS messages_ref ON messages (provider_ref);
CREATE TABLE IF NOT EXISTS optouts (
    guest_ref     TEXT PRIMARY KEY,
    restaurant_id TEXT,
    at            TEXT NOT NULL
);
"""


@dataclass
class Row:
    request_id: str
    restaurant_id: str
    guest_ref: str
    status: str
    dry_run: bool
    slot_at: float
    request: dict | None
    result: dict


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def _query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _write(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    @staticmethod
    def _row(row: sqlite3.Row) -> Row:
        return Row(
            request_id=row["request_id"],
            restaurant_id=row["restaurant_id"],
            guest_ref=row["guest_ref"],
            status=row["status"],
            dry_run=bool(row["dry_run"]),
            slot_at=row["slot_at"],
            request=json.loads(row["request"]) if row["request"] else None,
            result=json.loads(row["result"]),
        )

    def get(self, request_id: str) -> Row | None:
        rows = self._query("SELECT * FROM messages WHERE request_id = ?", (request_id,))
        return self._row(rows[0]) if rows else None

    def find_by_ref(self, provider_ref: str) -> Row | None:
        rows = self._query("SELECT * FROM messages WHERE provider_ref = ?", (provider_ref,))
        return self._row(rows[0]) if rows else None

    def save(
        self,
        result: dict,
        *,
        restaurant_id: str,
        guest_ref: str,
        slot_at: float,
        request: dict | None = None,
    ) -> None:
        """Insert or replace. `request` is kept only while the message still waits to be sent."""
        self._write(
            "INSERT OR REPLACE INTO messages (request_id, restaurant_id, guest_ref, status, dry_run,"
            " slot_at, claimed, provider_ref, request, result) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)",
            (
                result["request_id"],
                restaurant_id,
                guest_ref,
                result["status"],
                int(result["dry_run"]),
                slot_at,
                result["provider_ref"],
                json.dumps(request, ensure_ascii=False) if request and result["status"] == "queued" else None,
                json.dumps(result, ensure_ascii=False),
            ),
        )

    def claim(self, request_id: str) -> bool:
        """Atomically take a queued message for sending, so it cannot go out twice."""
        return bool(
            self._write(
                "UPDATE messages SET claimed = 1 WHERE request_id = ? AND status = 'queued' AND claimed = 0",
                (request_id,),
            )
        )

    def due(self, now: float) -> list[str]:
        rows = self._query(
            "SELECT request_id FROM messages WHERE status = 'queued' AND claimed = 0 AND slot_at <= ?"
            " ORDER BY slot_at",
            (now,),
        )
        return [row["request_id"] for row in rows]

    def interrupted(self) -> list[Row]:
        """Claimed but never finished: the process died while sending."""
        rows = self._query("SELECT * FROM messages WHERE status = 'queued' AND claimed = 1")
        return [self._row(row) for row in rows]

    def queued_for_guest(self, guest_ref: str) -> list[Row]:
        rows = self._query(
            "SELECT * FROM messages WHERE guest_ref = ? AND status = 'queued' AND claimed = 0", (guest_ref,)
        )
        return [self._row(row) for row in rows]

    def count_contacts(
        self,
        restaurant_id: str,
        guest_ref: str,
        *,
        since: float,
        until: float,
        exclude: str,
        include_dry_run: bool,
        statuses: tuple[str, ...],
    ) -> int:
        """Messages to this guest with a send slot strictly inside (since, until)."""
        marks = ",".join("?" * len(statuses))
        rows = self._query(
            f"SELECT COUNT(*) AS n FROM messages WHERE restaurant_id = ? AND guest_ref = ? AND slot_at > ?"
            f" AND slot_at < ? AND request_id != ? AND dry_run <= ? AND status IN ({marks})",
            (restaurant_id, guest_ref, since, until, exclude, int(include_dry_run), *statuses),
        )
        return rows[0]["n"]

    def opt_out(self, guest_ref: str, restaurant_id: str | None, at: str) -> None:
        self._write(
            "INSERT OR IGNORE INTO optouts (guest_ref, restaurant_id, at) VALUES (?, ?, ?)",
            (guest_ref, restaurant_id, at),
        )

    def is_opted_out(self, guest_ref: str) -> bool:
        return bool(self._query("SELECT 1 FROM optouts WHERE guest_ref = ?", (guest_ref,)))
