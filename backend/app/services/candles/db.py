"""db.py — the SQLite candle store (independence + fast local reads). One row per (symbol, interval,
open_time); the PK makes range reads and idempotent upserts (INSERT OR REPLACE) both cheap. Prices are REAL
on the CANONICAL scale (see symbols.py). Lives at app/db/candles.db (CANDLES_DB_PATH, CANDLE_DB-overridable),
schema in app/db/candles_schema.sql (CREATE TABLE IF NOT EXISTS -- safe to delete and let this recreate it,
same pattern as services/identity/db.py). WAL so the backfill/collector can write while the API reads.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app.core.config import CANDLES_DB_PATH, CANDLES_SCHEMA_PATH


def get_conn() -> sqlite3.Connection:
    Path(CANDLES_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CANDLES_DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(CANDLES_SCHEMA_PATH.read_text())
    return conn


def upsert_candles(conn: sqlite3.Connection, symbol: str, interval: str, rows) -> int:
    """rows: iterable of (open_time_ms, o, h, l, c, v) already on the canonical scale. Idempotent."""
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO candle "
            "(symbol, interval, open_time, open, high, low, close, volume) VALUES (?,?,?,?,?,?,?,?)",
            [(symbol, interval, int(t), float(o), float(h), float(l), float(c), float(v))
             for (t, o, h, l, c, v) in rows],
        )
    return len(rows) if hasattr(rows, "__len__") else 0


def read_candles(conn: sqlite3.Connection, symbol: str, interval: str,
                 start_ms: int | None = None, limit: int = 1500) -> list[dict]:
    """Most-recent `limit` candles (optionally since start_ms), returned oldest->newest for charting."""
    if start_ms is not None:
        rows = conn.execute(
            "SELECT open_time, open, high, low, close, volume FROM candle "
            "WHERE symbol=? AND interval=? AND open_time>=? ORDER BY open_time ASC LIMIT ?",
            (symbol, interval, int(start_ms), limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT open_time, open, high, low, close, volume FROM candle "
            "WHERE symbol=? AND interval=? ORDER BY open_time DESC LIMIT ?",
            (symbol, interval, limit),
        ).fetchall()
        rows = rows[::-1]
    return [dict(r) for r in rows]
