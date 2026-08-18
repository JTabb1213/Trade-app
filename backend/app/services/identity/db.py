"""
db.py — connection + schema for the self-service accounts/wallets database (app/db/accounts_v2.db,
schema in app/db/accounts_v2_schema.sql). Holds real login/wallet ROWS as ground truth (not a
rebuildable ingest cache), so don't delete it once it has real accounts in it.

Schema setup runs ONCE per process (the first get_conn migrates, via migrate.py), not on every connect:
re-running the DDL per connection was wasted work AND took a write lock each time, and — because
`CREATE TABLE IF NOT EXISTS` never alters an existing table — it silently let the schema file drift from
the real DB. migrate.py reconciles that drift; here we just make sure it's applied exactly once.
"""
from __future__ import annotations

import sqlite3
import threading

from app.core.config import ACCOUNTS_V2_DB_PATH
from app.services.identity import migrate

_migrated = False
_migrate_lock = threading.Lock()


def _ensure_migrated(conn: sqlite3.Connection) -> None:
    """Run migrations on the first connection of this process; every later get_conn skips straight through."""
    global _migrated
    if _migrated:
        return
    with _migrate_lock:
        if _migrated:
            return
        migrate.migrate(conn)
        _migrated = True


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(ACCOUNTS_V2_DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    _ensure_migrated(conn)
    return conn
