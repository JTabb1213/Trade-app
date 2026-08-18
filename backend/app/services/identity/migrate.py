"""migrate.py — schema setup + migrations for accounts_v2.db, run ONCE per process (see db.py's
_ensure_migrated), not per-connect.

Why this exists: the old approach re-ran the schema file's `CREATE TABLE IF NOT EXISTS` on every
connection. That silently NEVER alters an existing table, so any column added to the schema file after
a DB was first created was simply missing from that DB forever (the local accounts_v2.db proves it: its
`account` table lacked kdf_salt/kdf_iterations/sync_enabled/max_order_usd, and `wallet` still had the old
UNIQUE(venue, address)). This module makes setup actually RECONCILE an existing DB to the target — adding
missing columns and rebuilding the one changed constraint — and stamps PRAGMA user_version so a migrated
DB is skipped on the next process start.

All steps are idempotent and safe to run from two processes at once (aa-demo + aa-dashboard-backend both
open this file): SQLite's write lock serializes them, the constraint rebuild re-checks under an IMMEDIATE
lock, and a duplicate-column ALTER is caught. The whole thing is a no-op once user_version == _VERSION.
"""
from __future__ import annotations

import sqlite3

from app.core.config import ACCOUNTS_V2_SCHEMA_PATH

_VERSION = 2   # bump when adding a migration step below

_SCHEMA_TEXT = ACCOUNTS_V2_SCHEMA_PATH.read_text()

# Columns the schema file grew after early DBs were created — added idempotently to `account`. Each value
# is the full column definition ALTER TABLE ADD COLUMN needs (NOT NULL is only allowed WITH a DEFAULT).
_ACCOUNT_COLUMNS: dict[str, str] = {
    "kdf_salt": "kdf_salt TEXT",
    "kdf_iterations": "kdf_iterations INTEGER",
    "sync_enabled": "sync_enabled INTEGER NOT NULL DEFAULT 1",
    "max_order_usd": "max_order_usd REAL NOT NULL DEFAULT 50.0",
}

# v2: session idle-expiry support (see auth.py). Nullable — existing tokens are treated as last-used at
# their created_at until the first request bumps this.
_SESSION_COLUMNS: dict[str, str] = {
    "last_used_at": "last_used_at TEXT",
}

# The TARGET wallet definition, snapshotted here (a migration must be an immutable snapshot, NOT a
# reference to the evolving schema file — that indirection is what let the drift hide). Only the UNIQUE
# clause differs from the old table; the columns are identical.
_WALLET_NEW_DDL = """
CREATE TABLE wallet (
    id             INTEGER PRIMARY KEY,
    sub_account_id INTEGER NOT NULL REFERENCES sub_account(id),
    venue          TEXT NOT NULL,
    chain          TEXT,
    address        TEXT,
    label          TEXT,
    trade_credentials_encrypted   BLOB,
    custody_mode                  TEXT NOT NULL DEFAULT 'local',
    custody_credentials_encrypted BLOB,
    active         INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL,
    UNIQUE (sub_account_id, venue, address)
)
"""
_WALLET_INDEX = "CREATE INDEX IF NOT EXISTS idx_wallet_sub_account ON wallet(sub_account_id)"


def migrate(conn: sqlite3.Connection) -> None:
    """Bring `conn`'s database up to _VERSION. Idempotent; a no-op once already at that version."""
    if conn.execute("PRAGMA user_version").fetchone()[0] >= _VERSION:
        return
    conn.executescript(_SCHEMA_TEXT)                     # create any missing tables/indexes (fresh DB)
    _ensure_columns(conn, "account", _ACCOUNT_COLUMNS)   # add columns CREATE-IF-NOT-EXISTS silently skipped
    _ensure_columns(conn, "session", _SESSION_COLUMNS)   # v2: last_used_at for idle expiry
    _migrate_wallet_unique(conn)                         # rebuild the one changed UNIQUE constraint
    conn.execute(f"PRAGMA user_version = {_VERSION}")
    conn.commit()


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """ALTER TABLE ADD COLUMN for any column not already present. Idempotent; tolerates a concurrent
    process having just added the same column (duplicate-column error is swallowed)."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, coldef in columns.items():
        if name in have:
            continue
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {coldef}")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e).lower():
                raise   # a real error, not the benign "another process beat us to it"


def _wallet_unique_is_current(sql: str) -> bool:
    norm = " ".join(sql.split()).replace("UNIQUE(", "UNIQUE (")
    return "UNIQUE (sub_account_id, venue, address)" in norm


def _migrate_wallet_unique(conn: sqlite3.Connection) -> None:
    """Change wallet's UNIQUE(venue, address) -> UNIQUE(sub_account_id, venue, address). SQLite can't ALTER
    a constraint, so this rebuilds the table (copy → drop → rename) inside one transaction — atomic, so any
    failure rolls back and the real (key-bearing) wallet rows are never left half-migrated. Copies columns
    by NAME, so it's correct even if the live table carries extra drift columns; id is preserved, so the
    subscription_wallet FK stays valid (foreign_keys briefly OFF per SQLite's table-rebuild guidance)."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='wallet'").fetchone()
    if row is None:
        return                                   # no wallet table yet (brand-new DB already made by schema)
    sql = row[0]
    if _wallet_unique_is_current(sql):
        return                                   # already migrated
    if "venue, address" not in " ".join(sql.split()).replace("UNIQUE(", "UNIQUE ("):
        return                                   # an unrecognized shape — don't touch it

    old_cols = [r[1] for r in conn.execute("PRAGMA table_info(wallet)").fetchall()]
    conn.execute("PRAGMA foreign_keys = OFF")    # must be set OUTSIDE a transaction
    try:
        conn.execute("BEGIN IMMEDIATE")          # grab the write lock now, then re-check under it
        cur = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='wallet'").fetchone()
        if cur is not None and _wallet_unique_is_current(cur[0]):
            conn.execute("COMMIT")               # a concurrent process migrated it between our check + lock
            return
        conn.execute("ALTER TABLE wallet RENAME TO _wallet_old")
        conn.execute(_WALLET_NEW_DDL)
        new_cols = [r[1] for r in conn.execute("PRAGMA table_info(wallet)").fetchall()]
        shared = ", ".join(c for c in new_cols if c in old_cols)
        conn.execute(f"INSERT INTO wallet ({shared}) SELECT {shared} FROM _wallet_old")
        conn.execute("DROP TABLE _wallet_old")
        conn.execute(_WALLET_INDEX)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
