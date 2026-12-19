"""DuckDB connection helpers."""
from __future__ import annotations

import threading
from pathlib import Path

import duckdb
import pandas as pd

from .config import DATA_DIR, db_path

_lock = threading.Lock()
_conns: dict[str, duckdb.DuckDBPyConnection] = {}


def connect(path: Path | str | None = None, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """One shared connection per file per process (DuckDB allows one writer process)."""
    p = str(path or db_path())
    with _lock:
        con = _conns.get(p)
        if con is None:
            con = duckdb.connect(p, read_only=read_only)
            _conns[p] = con
        return con


def close_all() -> None:
    with _lock:
        for con in _conns.values():
            try:
                con.close()
            except Exception:
                pass
        _conns.clear()


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute((DATA_DIR / "schema.sql").read_text(encoding="utf-8"))


def df(sql: str, params: list | tuple | None = None, con: duckdb.DuckDBPyConnection | None = None) -> pd.DataFrame:
    con = con or connect()
    with _lock:
        cur = con.cursor()
        try:
            return cur.execute(sql, params or []).df()
        finally:
            cur.close()


def execute(sql: str, params: list | tuple | None = None, con: duckdb.DuckDBPyConnection | None = None) -> None:
    con = con or connect()
    with _lock:
        cur = con.cursor()
        try:
            cur.execute(sql, params or [])
        finally:
            cur.close()


def scalar(sql: str, params: list | tuple | None = None, con: duckdb.DuckDBPyConnection | None = None):
    con = con or connect()
    with _lock:
        cur = con.cursor()
        try:
            row = cur.execute(sql, params or []).fetchone()
            return row[0] if row else None
        finally:
            cur.close()


def has_data(con: duckdb.DuckDBPyConnection | None = None) -> bool:
    try:
        return (scalar("SELECT count(*) FROM orders", con=con) or 0) > 0
    except duckdb.Error:
        return False
