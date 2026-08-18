"""activity_store.py — read/write helpers for the ACTIVITY mirror (portfolio.db: wallet_fill / wallet_funding
/ wallet_ledger). WRITE side is the collector's activity-reconcile step; READ side is services/portfolio/
activity.py (the /me/activity routes). Everything is keyed by ADDRESS — one event history per address serves
every account that tracks it, the same address-domain contract as the value mirror (snapshots.py).

Raw HL event dicts are stored verbatim as JSON in `raw`; the extracted columns exist only for dedupe (the
PK) and filtering (time / coin). Reads return the parsed raw dicts so build_activity consumes them exactly as
the live path does. INSERT OR IGNORE makes incremental re-fetch overlaps (the collector re-pulls a small time
window each cycle) idempotent.
"""
from __future__ import annotations

import json

from app.services.portfolio.db import get_conn


def _fill_id(f: dict) -> str:
    """HL's unique per-fill trade id, as a string. Fall back to a composed key on the rare fill that lacks a
    `tid` so we never drop or double-count an event."""
    tid = f.get("tid")
    if tid is not None:
        return str(tid)
    return f"{f.get('hash', '')}:{f.get('oid', '')}:{f.get('time', '')}:{f.get('px', '')}:{f.get('sz', '')}"


def append_events(address: str, fills: list[dict], funding: list[dict], ledger: list[dict]) -> None:
    """Append a batch of raw events for one address, deduped (INSERT OR IGNORE). Ledger rows without a
    `hash` are skipped (can't dedupe them safely) — HL always sends one in practice. Funding rows are
    keyed on (wallet_address, coin, time_ms), NOT hash -- see wallet_funding's own schema comment: every
    funding accrual shares the same placeholder hash, so a hash-based key would collapse them all into one."""
    conn = get_conn()
    try:
        with conn:
            if fills:
                conn.executemany(
                    "INSERT OR IGNORE INTO wallet_fill (wallet_address, fill_id, time_ms, coin, raw) "
                    "VALUES (?,?,?,?,?)",
                    [(address, _fill_id(f), int(f.get("time", 0)), f.get("coin", ""), json.dumps(f))
                     for f in fills])
            fund_rows = [(address, (f.get("delta") or {}).get("coin", ""), int(f.get("time", 0)),
                          f.get("hash", ""), json.dumps(f))
                         for f in funding]
            if fund_rows:
                conn.executemany(
                    "INSERT OR IGNORE INTO wallet_funding (wallet_address, coin, time_ms, hash, raw) "
                    "VALUES (?,?,?,?,?)", fund_rows)
            ledg_rows = [(address, e["hash"], int(e.get("time", 0)), json.dumps(e))
                         for e in ledger if e.get("hash")]
            if ledg_rows:
                conn.executemany(
                    "INSERT OR IGNORE INTO wallet_ledger (wallet_address, hash, time_ms, raw) "
                    "VALUES (?,?,?,?)", ledg_rows)
    finally:
        conn.close()


def has_fills(address: str) -> bool:
    """Whether we've ever stored a fill for this address — the collector's "first sight" test (full pull vs
    incremental). An address that genuinely never traded stays False, so it re-attempts a full pull cheaply."""
    conn = get_conn()
    try:
        return conn.execute("SELECT 1 FROM wallet_fill WHERE wallet_address = ? LIMIT 1",
                            (address,)).fetchone() is not None
    finally:
        conn.close()


def last_event_time(address: str) -> int | None:
    """Newest event time across all three stores — the incremental `startTime` seed (minus a small overlap).
    Uses the max over fills/funding/ledger so a quiet-trading window still advances the cursor."""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT MAX(t) AS t FROM ("
            "  SELECT MAX(time_ms) AS t FROM wallet_fill WHERE wallet_address = ?"
            "  UNION ALL SELECT MAX(time_ms) FROM wallet_funding WHERE wallet_address = ?"
            "  UNION ALL SELECT MAX(time_ms) FROM wallet_ledger WHERE wallet_address = ?)",
            (address, address, address)).fetchone()
        return row["t"]
    finally:
        conn.close()


def read_fills(address: str, coin: str | None = None) -> list[dict]:
    """Raw fill dicts for an address, oldest→newest. `coin` filters on the BARE ticker (dex prefix stripped),
    so 'SOL' matches both 'SOL' and 'xyz:SOL'."""
    conn = get_conn()
    try:
        if coin is None:
            rows = conn.execute(
                "SELECT raw FROM wallet_fill WHERE wallet_address = ? ORDER BY time_ms", (address,)
            ).fetchall()
        else:
            # match bare ticker: exact 'COIN' OR any '*:COIN'
            rows = conn.execute(
                "SELECT raw FROM wallet_fill WHERE wallet_address = ? "
                "AND (coin = ? OR coin LIKE ?) ORDER BY time_ms",
                (address, coin, f"%:{coin}")).fetchall()
    finally:
        conn.close()
    return [json.loads(r["raw"]) for r in rows]


def read_funding(address: str, coin: str | None = None) -> list[dict]:
    """Raw funding-event dicts for an address, oldest→newest (optionally filtered to a bare ticker)."""
    conn = get_conn()
    try:
        if coin is None:
            rows = conn.execute(
                "SELECT raw FROM wallet_funding WHERE wallet_address = ? ORDER BY time_ms", (address,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT raw FROM wallet_funding WHERE wallet_address = ? "
                "AND (coin = ? OR coin LIKE ?) ORDER BY time_ms",
                (address, coin, f"%:{coin}")).fetchall()
    finally:
        conn.close()
    return [json.loads(r["raw"]) for r in rows]


def read_ledger(address: str) -> list[dict]:
    """Raw non-trade ledger dicts for an address, oldest→newest."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT raw FROM wallet_ledger WHERE wallet_address = ? ORDER BY time_ms", (address,)
        ).fetchall()
    finally:
        conn.close()
    return [json.loads(r["raw"]) for r in rows]
