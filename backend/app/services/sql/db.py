"""
db.py — SQLite connection + schema. One file on disk (app/db/analytics.db, alongside accounts.db --
schema lives in app/db/analytics_schema.sql, same layout as accounts.db/schema.sql), fully
regenerable from the two sources of truth (HL fills, each strategy's trade log) -- safe to delete
any time, POST /portfolio/refresh + POST /strategies/refresh rebuild it.
"""
from __future__ import annotations

import sqlite3

from app.core.config import APP_ROOT

DB_PATH = APP_ROOT / "db" / "analytics.db"
SCHEMA_PATH = APP_ROOT / "db" / "analytics_schema.sql"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    return conn
