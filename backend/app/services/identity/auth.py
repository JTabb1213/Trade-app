"""
auth.py — signup/login/session for the self-service accounts subsystem. No new dependency: password
hashing uses stdlib hashlib's PBKDF2-HMAC-SHA256 (260k iterations, current OWASP-recommended floor),
not bcrypt/passlib -- this avoids repeating the compiled-dependency wheel snag `cryptography` already
hit once on this machine (see memory: hl-float-leverage-422-bug's sibling note / requirements pin).

Sessions are opaque server-side tokens (a `session` table row), not JWT: this backend is never exposed
publicly (server.py's own docstring), so there's no cross-service verification need that would justify
a signed/stateless token -- a plain lookup is simpler and a session is revoked by deleting one row.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from app.services.identity.db import get_conn

_PBKDF2_ITERATIONS = 260_000
_DEFAULT_KDF_ITERATIONS = 600_000   # what prelogin reports for an unknown user (see keystore/masterKey.ts)
# Absolute session lifetime. A token older than this is dead (deleted lazily on the next use). The browser
# re-locks the vault on every reload and re-derives everything from the master password on unlock (which
# mints a FRESH token), so a long-ish window here only affects a tab left open untouched for weeks — it is
# NOT "stay logged in without a password". Configurable via SESSION_TTL_DAYS.
_SESSION_TTL = timedelta(days=int(os.environ.get("SESSION_TTL_DAYS", "30")))
# IDLE lifetime: a token unused for this long is dead even if within the absolute TTL — so a leaked token
# (logs, clipboard) stops being a 30-day skeleton key. Bounds the blast radius of a stolen token to a week
# of INACTIVITY. Configurable via SESSION_IDLE_DAYS.
_SESSION_IDLE_TTL = timedelta(days=int(os.environ.get("SESSION_IDLE_DAYS", "7")))
# resolve_session runs on every authenticated request; only rewrite last_used_at when it's this stale, so a
# busy session isn't a DB write per call (idle granularity of an hour is plenty against a 7-day window).
_LAST_USED_WRITE_INTERVAL = timedelta(hours=1)


class AuthError(Exception):
    pass


def _deterministic_salt(username: str) -> str:
    """A stable, non-secret salt for an UNKNOWN username so prelogin's answer doesn't reveal whether an
    account exists. Real accounts return their stored random salt instead. Base64 of 16 bytes, so it is
    FORMAT-IDENTICAL to the client-generated salts real accounts store (newKdfSalt) — a hex-shaped dummy
    would let anyone probe which usernames exist by the salt's alphabet alone."""
    return base64.b64encode(hashlib.sha256(username.encode()).digest()[:16]).decode()


def prelogin(username: str) -> dict:
    """Return the KDF salt + iterations the client needs to re-derive this account's vault key + auth hash.
    Never reveals whether the account exists (unknown -> a deterministic dummy salt). No auth here.
    Case-insensitive + whitespace-tolerant (L3): matches signup's case-insensitive uniqueness check and
    login's case-insensitive lookup, so "Jack" and "jack" behave as the same account everywhere, including
    for accounts created before usernames were normalized to lowercase on signup."""
    username = username.strip()
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT kdf_salt, kdf_iterations FROM account WHERE name = ? COLLATE NOCASE AND active = 1",
            (username,),
        ).fetchone()
        if row is not None and row["kdf_salt"]:
            return {"kdf_salt": row["kdf_salt"],
                    "kdf_iterations": row["kdf_iterations"] or _DEFAULT_KDF_ITERATIONS}
        return {"kdf_salt": _deterministic_salt(username), "kdf_iterations": _DEFAULT_KDF_ITERATIONS}
    finally:
        conn.close()


def _hash_password(password: str, salt: bytes, iterations: int) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"{iterations}${salt.hex()}${digest.hex()}"


def _new_password_hash(password: str) -> str:
    return _hash_password(password, secrets.token_bytes(16), _PBKDF2_ITERATIONS)


def _verify_password(password: str, stored: str) -> bool:
    iterations_str, salt_hex, _ = stored.split("$")
    candidate = _hash_password(password, bytes.fromhex(salt_hex), int(iterations_str))
    return secrets.compare_digest(candidate, stored)


def signup(username: str, auth_hash: str, kdf_salt: str, kdf_iterations: int) -> tuple[str, str]:
    """Creates the account (no sub_account yet) and returns (token, canonical_username). The first
    book/"portfolio" is created lazily, together with its first wallet, by wallets.add_wallet — so a
    brand-new account never carries an empty phantom book. The PASSWORD never reaches here -- the client
    sends a derived `auth_hash` (keystore/masterKey.ts), which we hash again at rest; `kdf_salt`/
    `kdf_iterations` are stored so any device can re-derive the same vault key at login. Raises AuthError if
    the username is taken (case-insensitively -- see below) even by a differently-cased existing account.

    L3: usernames are trimmed + lowercased before storage, so every NEW account is canonical going forward
    (routes/auth.py's SignupBody already restricts new signups to a safe charset/length); the uniqueness
    check is case-insensitive regardless, so "jack" is rejected as taken if "Jack" already exists even
    though that older row predates this normalization and is stored mixed-case."""
    username = username.strip().lower()
    now = datetime.now(timezone.utc).isoformat()
    conn = get_conn()
    try:
        try:
            with conn:
                existing = conn.execute(
                    "SELECT 1 FROM account WHERE name = ? COLLATE NOCASE", (username,)
                ).fetchone()
                if existing is not None:
                    raise AuthError(f"username {username!r} is already taken")
                cur = conn.execute(
                    "INSERT INTO account (name, password_hash, kdf_salt, kdf_iterations, active, created_at) "
                    "VALUES (?,?,?,?,1,?)",
                    (username, _new_password_hash(auth_hash), kdf_salt, kdf_iterations, now),
                )
                account_id = cur.lastrowid
        except sqlite3.IntegrityError:
            # two concurrent signups raced past the SELECT; the UNIQUE(name) constraint caught the loser —
            # surface the same clean 409 the pre-check gives, not an unhandled 500.
            raise AuthError(f"username {username!r} is already taken")
        return _create_session(conn, account_id), username
    finally:
        conn.close()


def login(username: str, auth_hash: str) -> str:
    """Verify the client-derived `auth_hash` against the stored hash. The password never reaches here.
    Case-insensitive + whitespace-tolerant lookup (L3, matches prelogin/signup) -- an account stored as
    "Jack" (pre-normalization) logs in under "jack" or "Jack" alike."""
    username = username.strip()
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT id, password_hash FROM account WHERE name = ? COLLATE NOCASE AND active = 1", (username,)
        ).fetchone()
        if row is None or not _verify_password(auth_hash, row["password_hash"]):
            raise AuthError("invalid username or password")
        return _create_session(conn, row["id"])
    finally:
        conn.close()


def _create_session(conn, account_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    with conn:
        conn.execute("INSERT INTO session (token, account_id, created_at, last_used_at) VALUES (?,?,?,?)",
                     (token, account_id, now, now))
        # Opportunistic sweep: every login is a chance to clear tokens that have died (absolute OR idle
        # expiry), so the table can't grow forever with rows nobody will ever present again. ISO-8601 UTC
        # timestamps sort lexicographically, so a string compare against the cutoffs is correct here.
        conn.execute(
            "DELETE FROM session WHERE created_at < ? OR COALESCE(last_used_at, created_at) < ?",
            ((now_dt - _SESSION_TTL).isoformat(), (now_dt - _SESSION_IDLE_TTL).isoformat()),
        )
    return token


def resolve_session(token: str) -> int | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT account_id, created_at, last_used_at FROM session WHERE token = ?",
                           (token,)).fetchone()
        if row is None:
            return None
        now = datetime.now(timezone.utc)
        created = datetime.fromisoformat(row["created_at"])
        last_used = datetime.fromisoformat(row["last_used_at"]) if row["last_used_at"] else created
        # Dead if past the ABSOLUTE lifetime or the IDLE window. Lazy cleanup: delete so it can't be reused.
        if now - created > _SESSION_TTL or now - last_used > _SESSION_IDLE_TTL:
            with conn:
                conn.execute("DELETE FROM session WHERE token = ?", (token,))
            return None
        # Refresh the idle clock, but only when it's gone stale — a busy session isn't a write per request.
        if now - last_used > _LAST_USED_WRITE_INTERVAL:
            with conn:
                conn.execute("UPDATE session SET last_used_at = ? WHERE token = ?", (now.isoformat(), token))
        return row["account_id"]
    finally:
        conn.close()


def logout(token: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM session WHERE token = ?", (token,))
    finally:
        conn.close()
