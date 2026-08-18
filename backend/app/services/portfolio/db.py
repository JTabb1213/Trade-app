"""db.py — connection for the portfolio-value mirror (app/db/portfolio.db). Same shape as
services/candles/db.py: its own file, WAL so the collector can write while the API reads, and the schema
(re)applied on every connect (CREATE TABLE IF NOT EXISTS -- safe to delete and let this recreate it, since
it's a cache rebuildable from HL). Independent of accounts_v2.db so the collector is the SOLE writer here.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app.core.config import PORTFOLIO_DB_PATH, PORTFOLIO_SCHEMA_PATH


def get_conn() -> sqlite3.Connection:
    Path(PORTFOLIO_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(PORTFOLIO_DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(PORTFOLIO_SCHEMA_PATH.read_text())
    return conn
