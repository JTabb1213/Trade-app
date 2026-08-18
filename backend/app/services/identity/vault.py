"""vault.py — cross-device vault sync store. The server is a DUMB CIPHERTEXT LOCKER here: it holds the
browser's encrypted vault items (owner keys / secret phrase as AES-GCM ciphertext it can't decrypt, plus a
small plaintext phrase-index number) so a new device gets them on login instead of re-importing. It never
sees a vault key or any plaintext key material -- see keystore/vault.ts / session.ts for the client side.

Everything is gated on account.sync_enabled: with sync off, reads return nothing and writes are ignored, so
a future settings toggle just flips that flag (and calls purge). Design: db/PASTE_KEY_FLOW.md."""
from __future__ import annotations

from datetime import datetime, timezone

from app.services.identity.db import get_conn

# Real usage is ~2-3 rows per wallet (a key + occasionally a phrase/index) plus the 2 phrase rows -- a normal
# account never gets near this. It exists to cap what an authenticated caller can write into accounts_v2.db
# per account: each row is up to 128B name + 20KB value (routes/vault.py's own Field limits), and on the
# public instance (euitrades.xyz) signup is open, so without a ceiling a single account could grow the file
# without bound. 200 rows is ~100 wallets' worth of headroom -- generous for real use, small next to "unbounded".
MAX_VAULT_ITEMS_PER_ACCOUNT = 200


class VaultError(Exception):
    """A user-fixable vault-write problem (today: over the per-account item cap)."""


def _sync_enabled(conn, account_id: int) -> bool:
    row = conn.execute("SELECT sync_enabled FROM account WHERE id = ?", (account_id,)).fetchone()
    return bool(row and row["sync_enabled"])


def list_items(account_id: int) -> list[dict]:
    """All encrypted vault items for the account (empty if sync is disabled)."""
    conn = get_conn()
    try:
        if not _sync_enabled(conn, account_id):
            return []
        rows = conn.execute(
            "SELECT name, value FROM vault_item WHERE account_id = ?", (account_id,)
        ).fetchall()
        return [{"name": r["name"], "value": r["value"]} for r in rows]
    finally:
        conn.close()


def upsert_item(account_id: int, name: str, value: str) -> None:
    """Store/replace one encrypted item. No-op if sync is disabled for the account. Raises VaultError if
    this would be a NEW row (a name the account doesn't already have) past MAX_VAULT_ITEMS_PER_ACCOUNT --
    replacing an EXISTING item's value is always allowed regardless of the count, since it doesn't grow the
    table."""
    conn = get_conn()
    try:
        if not _sync_enabled(conn, account_id):
            return
        now = datetime.now(timezone.utc).isoformat()
        # BEGIN IMMEDIATE grabs the write lock before the count check, so two concurrent NEW items can't
        # both read "under the cap" and together land one over it (the second waits for the first's commit).
        conn.execute("BEGIN IMMEDIATE")
        try:
            exists = conn.execute(
                "SELECT 1 FROM vault_item WHERE account_id = ? AND name = ?", (account_id, name)
            ).fetchone() is not None
            if not exists:
                count = conn.execute(
                    "SELECT COUNT(*) FROM vault_item WHERE account_id = ?", (account_id,)
                ).fetchone()[0]
                if count >= MAX_VAULT_ITEMS_PER_ACCOUNT:
                    raise VaultError(
                        f"this account has reached its {MAX_VAULT_ITEMS_PER_ACCOUNT}-item vault sync limit"
                    )
            conn.execute(
                "INSERT INTO vault_item (account_id, name, value, updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(account_id, name) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (account_id, name, value, now),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def delete_item(account_id: int, name: str) -> None:
    """Remove one item (always allowed, so turning sync off can still purge)."""
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM vault_item WHERE account_id = ? AND name = ?", (account_id, name))
    finally:
        conn.close()


def purge(account_id: int) -> None:
    """Delete every vault item for the account (used when a user turns sync off)."""
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM vault_item WHERE account_id = ?", (account_id,))
    finally:
        conn.close()


def get_sync_enabled(account_id: int) -> bool:
    conn = get_conn()
    try:
        return _sync_enabled(conn, account_id)
    finally:
        conn.close()


def set_sync_enabled(account_id: int, enabled: bool) -> None:
    """Flip the account's cloud-sync flag. Turning sync OFF also PURGES the server-side ciphertext (the local
    browser vault is untouched); turning it ON lets the next login/push seed the server again."""
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE account SET sync_enabled = ? WHERE id = ?",
                         (1 if enabled else 0, account_id))
    finally:
        conn.close()
    if not enabled:
        purge(account_id)
