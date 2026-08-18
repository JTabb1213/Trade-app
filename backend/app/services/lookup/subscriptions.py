"""
subscriptions.py — how many LIVE accounts are currently trading each strategy.

Read-only over the live bots' own accounts.db (config.ACCOUNTS_DB_PATH, schema.sql): counts ACTIVE
(account, subscription) pairs per strategy. Never decrypts anything -- it only ever does COUNT(*), so
the encrypted api_wallet_key/telegram columns are never touched. Paper twins are NOT counted: they
live in each bot's config.json, not in accounts.db, and aren't real accounts trading real money.

Fail-soft by design: if the DB file isn't present (e.g. local dev without it) or the query fails, every
strategy just reports 0 rather than breaking the Strategies page. Opened read-only (mode=ro) so the
dashboard can never accidentally write to the bots' source-of-truth database.
"""
from __future__ import annotations

import sqlite3

from app.core.config import ACCOUNTS_DB_PATH


def active_account_counts() -> dict[str, int]:
    """{strategy: # of active live accounts subscribed}. Empty dict if the DB is absent/unreadable;
    callers should treat a missing strategy key as 0."""
    if not ACCOUNTS_DB_PATH.exists():
        return {}
    try:
        conn = sqlite3.connect(f"file:{ACCOUNTS_DB_PATH}?mode=ro", uri=True)
    except sqlite3.OperationalError:
        return {}
    try:
        rows = conn.execute(
            """SELECT s.strategy, COUNT(*) AS n
                 FROM subscriptions s JOIN accounts a ON a.name = s.account_name
                WHERE s.active = 1 AND a.active = 1
                GROUP BY s.strategy"""
        ).fetchall()
        return {strategy: n for strategy, n in rows}
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def active_account_count(strategy: str) -> int:
    """Convenience single-strategy lookup -- 0 when the strategy has no active subscriptions."""
    return active_account_counts().get(strategy, 0)


def subscriptions_for_address(address: str) -> list[dict]:
    """Which strategy (if any) a wallet ADDRESS is subscribed to. address -> accounts.name ->
    subscription. Returns a list (0 or 1 rows -- address is UNIQUE in accounts and there's one
    subscription per account) of {account_name, account_active, strategy, trade_usd, leverage,
    isolated, subscription_active}. Empty list = the address isn't a known account at all; a row
    with strategy=None = a known account that has no subscription yet.

    LEFT JOIN so a known-but-unsubscribed account still surfaces. Address match is case-insensitive
    (accounts.db stores checksummed mixed-case; a user may paste lowercase). Read-only (mode=ro),
    fail-soft to [] if the DB is absent/unreadable -- same contract as active_account_counts."""
    if not ACCOUNTS_DB_PATH.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{ACCOUNTS_DB_PATH}?mode=ro", uri=True)
    except sqlite3.OperationalError:
        return []
    conn.row_factory = sqlite3.Row   # so dict(r) below yields named columns
    try:
        rows = conn.execute(
            """SELECT a.name AS account_name, a.active AS account_active,
                      s.strategy, s.trade_usd, s.leverage, s.isolated,
                      s.active AS subscription_active
                 FROM accounts a
                 LEFT JOIN subscriptions s ON s.account_name = a.name
                WHERE lower(a.address) = lower(?)""",
            (address,),
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()
