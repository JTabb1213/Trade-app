"""
wallets.py — CRUD for wallets under an account's default 'Main' sub_account (the home-base book from
ACCOUNTS_DESIGN.md), plus attaching an HL AGENT key so a wallet can TRADE. Adding a wallet is still
ADDRESS-ONLY (view-only, custody_mode='none'); separately, set_trade_key attaches a validated,
Fernet-encrypted agent key (trade-only, cannot withdraw -- see db/PASTE_KEY_FLOW.md), the ONE place
this module needs ACCOUNTS_DB_MASTER_KEY. Owner/custody keys are never stored. A wallet is filed under a
sub_account (book): add_wallet defaults to 'Main' but can target any of the account's books, and
move_wallet reassigns it -- see sub_accounts.py for book CRUD.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from app.core.addresses import normalize_evm_address
from app.services.hl import hl_agent
from app.services.identity import crypto
from app.services.identity.db import get_conn

# Venues whose `address` is an EVM address — validated + lowercased on add. Other venues (a paper wallet,
# an API-key-only CEX) carry a NULL/opaque address and are left untouched.
_EVM_VENUES = {"hyperliquid", "arbitrum", "ethereum"}


class WalletError(Exception):
    pass


class TradeNotEnabledError(WalletError):
    """The wallet exists (so NOT a 404) but has no trade key attached yet -- call set_trade_key
    ("Enable trading") first. A subclass of WalletError so existing `except WalletError` call sites
    still catch it; routes that want a more specific 400 (vs. 404 for "no such wallet") can catch this
    first."""


def _row_to_wallet(row: sqlite3.Row) -> dict:
    """Row -> dict, coercing SQLite's 0/1 `trade_enabled` to a real bool. Never includes the key blob."""
    d = dict(row)
    if "trade_enabled" in d:
        d["trade_enabled"] = bool(d["trade_enabled"])
    return d


def _default_sub_account_id(conn: sqlite3.Connection, account_id: int) -> int:
    """The book a wallet lands in when none is specified: the account's first (oldest) book, or -- if the
    account has none yet (a fresh signup) -- a freshly created 'Main' book. CREATE-ON-DEMAND, so the account,
    its first portfolio, and its first wallet come into being together and no empty phantom book is ever left
    behind. Runs inside the caller's transaction (add_wallet), so a book created here rolls back if the wallet
    insert then fails (e.g. a duplicate)."""
    row = conn.execute(
        "SELECT id FROM sub_account WHERE account_id = ? AND active = 1 ORDER BY created_at, id LIMIT 1",
        (account_id,),
    ).fetchone()
    if row is not None:
        return row["id"]
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO sub_account (account_id, name, mode, active, created_at) VALUES (?,'Main','manual',1,?)",
        (account_id, now),
    )
    return cur.lastrowid


def _owned_sub_account_id(conn: sqlite3.Connection, account_id: int, sub_account_id: int) -> int:
    """Verify a book belongs to this account (never file/move a wallet under someone else's book).
    Raises WalletError (-> 404 at the route) if not. Inline here (a 1-line query) rather than importing
    sub_accounts, so this module stays free of that dependency's error type."""
    row = conn.execute(
        "SELECT id FROM sub_account WHERE id = ? AND account_id = ? AND active = 1",
        (sub_account_id, account_id),
    ).fetchone()
    if row is None:
        raise WalletError(f"no book {sub_account_id} on this account")
    return row["id"]


def list_wallets(account_id: int) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT w.id, w.venue, w.chain, w.address, w.label, w.custody_mode, w.created_at, "
            "s.id AS sub_account_id, s.name AS sub_account, "
            "(w.trade_credentials_encrypted IS NOT NULL) AS trade_enabled "
            "FROM wallet w JOIN sub_account s ON s.id = w.sub_account_id "
            "WHERE s.account_id = ? AND w.active = 1 ORDER BY w.created_at", (account_id,)
        ).fetchall()
        return [_row_to_wallet(r) for r in rows]
    finally:
        conn.close()


def all_hl_addresses() -> list[str]:
    """Every distinct Hyperliquid address tracked across ALL accounts — the set the portfolio collector
    snapshots. Deliberately NOT account-scoped (address-domain read): one value series per address serves
    every account that holds it, so the collector fetches each address once no matter how many books track
    it. Read-only; the collector never writes accounts_v2.db (its snapshots live in portfolio.db)."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT DISTINCT address FROM wallet WHERE active = 1 AND address IS NOT NULL "
            "AND venue = 'hyperliquid'"
        ).fetchall()
        return [r["address"] for r in rows]
    finally:
        conn.close()


def add_wallet(account_id: int, venue: str, address: str, chain: str | None = None,
               label: str | None = None, sub_account_id: int | None = None) -> dict:
    """Add a wallet (address-only) to a book. sub_account_id=None files it under the account's default book,
    creating that book on demand if the account has none yet (see _default_sub_account_id); pass one to file
    it under a specific book the account owns. The book-resolution and the wallet insert share ONE transaction
    so a lazily-created book rolls back if the wallet insert fails.

    Re-adding an address that was previously removed REACTIVATES the same row (delete_wallet soft-deletes,
    it doesn't erase -- see there) rather than erroring or inserting a duplicate that the UNIQUE constraint
    would reject anyway. Trading stays OFF on reactivation -- delete cleared the stored agent key, and
    silently restoring trade authority on a re-add would be surprising; re-enabling it is a deliberate,
    separate step."""
    venue = venue.strip()
    # Reject a garbage address at the door (before it reaches the DB, the collector, and Alchemy webhook
    # registration) and store the canonical lowercase form so the same wallet can't be added twice as
    # 0xAbC…/0xabc… (the DB's UNIQUE is case-sensitive). Non-EVM venues pass through unchanged.
    if venue in _EVM_VENUES:
        if not address or not address.strip():
            raise WalletError("an address is required for this venue")
        try:
            address = normalize_evm_address(address)
        except ValueError as e:
            raise WalletError(str(e))
    now = datetime.now(timezone.utc).isoformat()
    conn = get_conn()
    try:
        with conn:
            sub_id = (_default_sub_account_id(conn, account_id) if sub_account_id is None
                      else _owned_sub_account_id(conn, account_id, sub_account_id))
            existing = conn.execute(
                "SELECT id, active FROM wallet WHERE sub_account_id = ? AND venue = ? AND address = ?",
                (sub_id, venue, address),
            ).fetchone()
            if existing is not None and existing["active"]:
                raise WalletError(f"a wallet for {venue}:{address} already exists")
            if existing is not None:   # a soft-deleted row for this exact slot -- reactivate it in place
                conn.execute(
                    "UPDATE wallet SET active=1, chain=?, label=?, created_at=? WHERE id=?",
                    (chain, label, now, existing["id"]),
                )
                wallet_id = existing["id"]
            else:
                try:
                    cur = conn.execute(
                        "INSERT INTO wallet (sub_account_id, venue, chain, address, label, "
                        "custody_mode, active, created_at) VALUES (?,?,?,?,?,'none',1,?)",
                        (sub_id, venue, chain, address, label, now),
                    )
                    wallet_id = cur.lastrowid
                except sqlite3.IntegrityError:
                    # a concurrent request won the race between our SELECT above and this INSERT
                    raise WalletError(f"a wallet for {venue}:{address} already exists")
    finally:
        conn.close()
    return get_wallet(account_id, wallet_id)   # includes the book (sub_account) it landed in


def move_wallet(account_id: int, wallet_id: int, sub_account_id: int) -> dict:
    """Reassign a wallet to a different book under the same account. Both the wallet and the target book
    must belong to the caller. Returns the updated wallet."""
    get_wallet(account_id, wallet_id)                 # wallet ownership / existence (WalletError)
    conn = get_conn()
    try:
        target = _owned_sub_account_id(conn, account_id, sub_account_id)   # book ownership (WalletError)
        with conn:
            conn.execute("UPDATE wallet SET sub_account_id = ? WHERE id = ?", (target, wallet_id))
    finally:
        conn.close()
    return get_wallet(account_id, wallet_id)


def delete_wallet(account_id: int, wallet_id: int) -> None:
    """Soft-delete: flips active=0 and clears any stored trade key, rather than a hard DELETE. Matches every
    OTHER query in this module, which already filters on active=1 -- a hard delete was the odd one out, and
    would (once subscriptions land) dangle a subscription_wallet FK pointing at a row that no longer exists.
    The row surviving also means a re-add of the same address REACTIVATES it (see add_wallet) instead of
    hitting the UNIQUE constraint. trade_credentials_encrypted is cleared immediately (not left dangling on
    a deactivated row) -- deleting a wallet should revoke its trade authority right away, not just hide it."""
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(
                "UPDATE wallet SET active=0, trade_credentials_encrypted=NULL WHERE id = ? AND active = 1 "
                "AND sub_account_id IN (SELECT id FROM sub_account WHERE account_id = ?)",
                (wallet_id, account_id),
            )
        if cur.rowcount == 0:
            raise WalletError(f"no wallet {wallet_id} on this account")
    finally:
        conn.close()


def get_wallet(account_id: int, wallet_id: int) -> dict:
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT w.id, w.venue, w.chain, w.address, w.label, w.custody_mode, w.created_at, "
            "s.id AS sub_account_id, s.name AS sub_account, "
            "(w.trade_credentials_encrypted IS NOT NULL) AS trade_enabled FROM wallet w "
            "JOIN sub_account s ON s.id = w.sub_account_id "
            "WHERE w.id = ? AND s.account_id = ? AND w.active = 1", (wallet_id, account_id),
        ).fetchone()
        if row is None:
            raise WalletError(f"no wallet {wallet_id} on this account")
        return _row_to_wallet(row)
    finally:
        conn.close()


def set_trade_key(account_id: int, wallet_id: int, agent_key: str) -> dict:
    """Attach an HL AGENT (API) key to a wallet so it can TRADE (never withdraw). Validates the agent is
    approved for the wallet's address (HL extraAgents), then stores it Fernet-encrypted in
    trade_credentials_encrypted. custody_mode is untouched ('none') -- this key cannot move funds.
    Raises WalletError (unknown wallet), hl_agent.AgentValidationError (bad/expired/unapproved key), or
    crypto.CryptoError (master key missing). Returns the updated wallet dict + the agent's address."""
    crypto.ensure_configured()                        # fail fast on a misconfigured server (no HL call yet)
    wallet = get_wallet(account_id, wallet_id)        # WalletError if not found / not owned
    agent_addr = hl_agent.validate_agent(wallet["address"], agent_key)   # AgentValidationError if not approved
    _store_agent_key(wallet_id, agent_key)
    result = get_wallet(account_id, wallet_id)
    result["agent_address"] = agent_addr
    return result


def _store_agent_key(wallet_id: int, agent_key: str) -> None:
    """Encrypt + persist an agent key onto a wallet row. Caller has already done the ownership check and
    (for the paste path) validated the key -- this is only the write, so the plaintext key lives in-memory
    just long enough to encrypt."""
    blob = crypto.encrypt_json({"agent_private_key": agent_key.strip()})
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE wallet SET trade_credentials_encrypted = ? WHERE id = ?", (blob, wallet_id))
    finally:
        conn.close()


def remove_trade_key(account_id: int, wallet_id: int) -> dict:
    """Disable trading for a wallet by clearing its stored agent key. Idempotent (no-op if none set)."""
    get_wallet(account_id, wallet_id)                 # ownership check / WalletError
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE wallet SET trade_credentials_encrypted = NULL WHERE id = ?", (wallet_id,))
    finally:
        conn.close()
    return get_wallet(account_id, wallet_id)


def get_trade_key(account_id: int, wallet_id: int) -> str:
    """Decrypt and return the wallet's stored agent private key, for placing an order on its behalf (the
    Trade step). Raises WalletError if the wallet is unknown, or TradeNotEnabledError if it has no trade
    key attached. Lives next to the encrypt path so the plaintext key exists only in-memory, only for
    the duration of a trade."""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT w.trade_credentials_encrypted AS blob FROM wallet w "
            "JOIN sub_account s ON s.id = w.sub_account_id "
            "WHERE w.id = ? AND s.account_id = ? AND w.active = 1", (wallet_id, account_id),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise WalletError(f"no wallet {wallet_id} on this account")
    if row["blob"] is None:
        raise TradeNotEnabledError(f"wallet {wallet_id} has no trade key — enable trading first")
    return crypto.decrypt_json(row["blob"])["agent_private_key"]
