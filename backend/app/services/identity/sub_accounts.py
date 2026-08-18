"""sub_accounts.py — CRUD for a login's sub_accounts ("books" from ACCOUNTS_DESIGN.md), surfaced in the UI as
"portfolios": the P&L bucket that groups wallets and either trades manually or subscribes to a strategy. Books
are created ON DEMAND — the first one is made together with the account's first wallet (wallets.add_wallet),
and more are made explicitly here (e.g. one book per strategy). No book is special: any EMPTY book is
deletable, so a create-on-demand account can never be stranded with an undeletable empty one.

NO keys live here -- a sub_account is pure grouping (name + mode); blockchain credentials live only on
the wallet rows filed under it (see wallets.py). So: account (login) -> sub_account (book) -> wallet
(address + key)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from app.services.identity.db import get_conn

MODES = {"manual", "strategy", "paper"}


class SubAccountError(Exception):
    pass


def list_sub_accounts(account_id: int) -> list[dict]:
    """Every book under this account + how many wallets each holds, in creation order."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT s.id, s.name, s.mode, s.created_at, "
            "(SELECT COUNT(*) FROM wallet w WHERE w.sub_account_id = s.id AND w.active = 1) AS wallet_count "
            "FROM sub_account s WHERE s.account_id = ? AND s.active = 1 "
            "ORDER BY s.created_at, s.id", (account_id,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_sub_account(account_id: int, name: str, mode: str = "manual") -> dict:
    """Create a new book under this account. Name unique per account. Returns the new row (wallet_count 0)."""
    name = (name or "").strip()
    if not name:
        raise SubAccountError("book name can't be empty")
    if mode not in MODES:
        raise SubAccountError(f"mode must be one of {sorted(MODES)}")
    now = datetime.now(timezone.utc).isoformat()
    conn = get_conn()
    try:
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO sub_account (account_id, name, mode, active, created_at) VALUES (?,?,?,1,?)",
                    (account_id, name, mode, now),
                )
        except sqlite3.IntegrityError:
            raise SubAccountError(f"a book named '{name}' already exists on this account")
        row = conn.execute(
            "SELECT id, name, mode, created_at, 0 AS wallet_count FROM sub_account WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def delete_sub_account(account_id: int, sub_account_id: int) -> None:
    """Delete an EMPTY book. Refuses only if it still holds wallets (move them out first). Any book is
    deletable — create-on-demand means the account can always make a new one, so nothing needs protecting."""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT id, name FROM sub_account WHERE id = ? AND account_id = ? AND active = 1",
            (sub_account_id, account_id),
        ).fetchone()
        if row is None:
            raise SubAccountError(f"no book {sub_account_id} on this account")
        held = conn.execute(
            "SELECT COUNT(*) AS n FROM wallet WHERE sub_account_id = ? AND active = 1", (sub_account_id,)
        ).fetchone()["n"]
        if held:
            raise SubAccountError(f"book still holds {held} wallet(s) — move them out first")
        with conn:
            conn.execute("DELETE FROM sub_account WHERE id = ?", (sub_account_id,))
    finally:
        conn.close()
