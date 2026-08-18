"""crypto.py — Fernet secret encryption for accounts_v2 trade credentials
(wallet.trade_credentials_encrypted). Same convention + master key as app/db/add_account.py and the
schema's `*_encrypted` columns: one symmetric key (ACCOUNTS_DB_MASTER_KEY) held in backend/.env, never
in the DB.

Only the AGENT/trade key is ever encrypted here — trade-only authority that cannot withdraw (proven in
db/verify_hl_transfer_mechanics.py), so a limited blast radius. Owner/custody keys are NOT stored (see
db/PASTE_KEY_FLOW.md)."""
from __future__ import annotations

import json

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import ACCOUNTS_DB_MASTER_KEY


class CryptoError(Exception):
    """Master key missing/invalid, or a blob that won't decrypt. A server-config problem, not a user one."""


def ensure_configured() -> None:
    """Raise (before any slow work) if the master key isn't set — so a misconfigured server fails fast
    with a clear message instead of after an HL round-trip or a half-done write."""
    _fernet()


def _fernet() -> Fernet:
    if not ACCOUNTS_DB_MASTER_KEY:
        raise CryptoError(
            "ACCOUNTS_DB_MASTER_KEY is not set — cannot encrypt/decrypt trade credentials. "
            "Set it in backend/.env (see backend/.env.example)."
        )
    try:
        return Fernet(ACCOUNTS_DB_MASTER_KEY.encode())
    except Exception as e:  # noqa: BLE001 -- malformed key value
        raise CryptoError(f"ACCOUNTS_DB_MASTER_KEY is not a valid Fernet key: {e}") from e


def encrypt_json(obj: dict) -> bytes:
    """Encrypt a small JSON credential envelope (e.g. {'agent_private_key': '0x..'}) to a Fernet blob."""
    return _fernet().encrypt(json.dumps(obj).encode())


def decrypt_json(blob: bytes) -> dict:
    """Inverse of encrypt_json. Raises CryptoError on a wrong master key or corrupt blob."""
    try:
        return json.loads(_fernet().decrypt(bytes(blob)).decode())
    except InvalidToken as e:
        raise CryptoError("could not decrypt trade credentials (wrong ACCOUNTS_DB_MASTER_KEY or corrupt data)") from e
