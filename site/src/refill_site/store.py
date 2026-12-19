"""Our own SQLite: page views, events and pilot requests. Never in git (var/ or a Docker volume), never logged.

Visitors are counted with a daily salted hash of IP + user agent (raw IPs are not stored). Salts older than two
days are deleted, so yesterday's hashes cannot be linked to today's or recomputed later.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tashkent")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pageviews (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, day TEXT NOT NULL, path TEXT NOT NULL,
    lang TEXT, ref TEXT, visitor TEXT NOT NULL, bot INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS pv_day ON pageviews (day);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL,
    detail TEXT, visitor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ev_day ON events (day, kind);
CREATE TABLE IF NOT EXISTS pilots (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, restaurant TEXT NOT NULL, city TEXT NOT NULL,
    branches INTEGER NOT NULL, contact TEXT NOT NULL, contact_kind TEXT NOT NULL, lang TEXT,
    consent TEXT NOT NULL, visitor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS salts (day TEXT PRIMARY KEY, salt TEXT NOT NULL);
"""

BOT_UA = re.compile(r"bot|crawl|spider|slurp|curl|wget|python|httpx|aiohttp|go-http|java/|headless|monitor|"
                    r"uptime|preview|facebookexternalhit|telegram|whatsapp|scan", re.I)


def now() -> datetime:
    return datetime.now(TZ)


class Store:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.executescript(_SCHEMA)
        self._con.commit()
        self._lock = threading.Lock()

    def close(self) -> None:
        self._con.close()

    # ------------------------------------------------------------ visitors

    def _salt(self, day: str) -> str:
        row = self._con.execute("SELECT salt FROM salts WHERE day=?", (day,)).fetchone()
        if row:
            return row["salt"]
        salt = secrets.token_hex(16)
        self._con.execute("INSERT OR IGNORE INTO salts (day, salt) VALUES (?, ?)", (day, salt))
        cutoff = (datetime.fromisoformat(day) - timedelta(days=2)).date().isoformat()
        self._con.execute("DELETE FROM salts WHERE day < ?", (cutoff,))
        self._con.commit()
        return self._con.execute("SELECT salt FROM salts WHERE day=?", (day,)).fetchone()["salt"]

    def visitor(self, ip: str, ua: str, day: str | None = None) -> str:
        day = day or now().date().isoformat()
        with self._lock:
            salt = self._salt(day)
        return hashlib.sha256(f"{salt}|{ip}|{ua}".encode()).hexdigest()[:16]

    # ------------------------------------------------------------ writes

    def pageview(self, path: str, *, ip: str, ua: str, lang: str | None = None, ref: str | None = None) -> None:
        t = now()
        v = self.visitor(ip, ua, t.date().isoformat())
        with self._lock:
            self._con.execute("INSERT INTO pageviews (ts, day, path, lang, ref, visitor, bot) VALUES (?,?,?,?,?,?,?)",
                              (t.isoformat(timespec="seconds"), t.date().isoformat(), path[:120], (lang or "")[:8],
                               (ref or "")[:120], v, 1 if BOT_UA.search(ua or "") or not ua else 0))
            self._con.commit()

    def event(self, kind: str, detail: str = "", *, ip: str, ua: str) -> None:
        t = now()
        v = self.visitor(ip, ua, t.date().isoformat())
        with self._lock:
            self._con.execute("INSERT INTO events (ts, day, kind, detail, visitor) VALUES (?,?,?,?,?)",
                              (t.isoformat(timespec="seconds"), t.date().isoformat(), kind[:40], detail[:200], v))
            self._con.commit()

    def add_pilot(self, p: dict, *, ip: str, ua: str) -> int:
        t = now()
        v = self.visitor(ip, ua, t.date().isoformat())
        with self._lock:
            cur = self._con.execute(
                "INSERT INTO pilots (created_at, restaurant, city, branches, contact, contact_kind, lang, consent, "
                "visitor) VALUES (?,?,?,?,?,?,?,?,?)",
                (t.isoformat(timespec="seconds"), p["restaurant"], p["city"], p["branches"], p["contact"],
                 p["contact_kind"], p.get("lang") or "", p["consent"], v))
            self._con.commit()
            return int(cur.lastrowid)

    # ------------------------------------------------------------ reads

    def pilots(self) -> list[dict]:
        rows = self._con.execute("SELECT id, created_at, restaurant, city, branches, contact, contact_kind, lang, "
                                 "consent FROM pilots ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def stats(self, days: int = 14) -> dict:
        c = self._con
        since = (now().date() - timedelta(days=days - 1)).isoformat()
        human = "bot=0"
        per_day = [dict(r) for r in c.execute(
            f"SELECT day, COUNT(*) AS views, COUNT(DISTINCT visitor) AS visitors FROM pageviews "
            f"WHERE {human} AND day>=? GROUP BY day ORDER BY day", (since,))]
        ev_day = {}
        for r in c.execute("SELECT day, kind, COUNT(*) AS n FROM events WHERE day>=? GROUP BY day, kind", (since,)):
            ev_day.setdefault(r["day"], {})[r["kind"]] = r["n"]
        pil_day = {r["d"]: r["n"] for r in c.execute(
            "SELECT substr(created_at,1,10) AS d, COUNT(*) AS n FROM pilots GROUP BY d")}
        for row in per_day:
            row["events"] = ev_day.get(row["day"], {})
            row["pilots"] = pil_day.get(row["day"], 0)
        one = lambda q, *a: c.execute(q, a).fetchone()[0]  # noqa: E731
        return {
            "pilots": one("SELECT COUNT(*) FROM pilots"),
            "views": one(f"SELECT COUNT(*) FROM pageviews WHERE {human}"),
            "visitor_days": one(f"SELECT COUNT(*) FROM (SELECT DISTINCT day, visitor FROM pageviews WHERE {human})"),
            "bot_views": one("SELECT COUNT(*) FROM pageviews WHERE bot=1"),
            "events": {r["kind"]: r["n"] for r in c.execute("SELECT kind, COUNT(*) AS n FROM events GROUP BY kind")},
            "paths": [dict(r) for r in c.execute(
                f"SELECT path, COUNT(*) AS views, COUNT(DISTINCT day || visitor) AS visitors FROM pageviews "
                f"WHERE {human} GROUP BY path ORDER BY views DESC LIMIT 12")],
            "refs": [dict(r) for r in c.execute(
                f"SELECT ref, COUNT(*) AS views FROM pageviews WHERE {human} AND ref<>'' GROUP BY ref "
                f"ORDER BY views DESC LIMIT 10")],
            "langs": {r["lang"] or "?": r["n"] for r in c.execute(
                f"SELECT lang, COUNT(*) AS n FROM pageviews WHERE {human} GROUP BY lang")},
            "per_day": per_day,
        }
