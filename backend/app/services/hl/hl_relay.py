"""hl_relay.py — relay a BROWSER-SIGNED Hyperliquid exchange action (Fund = usdSend, Withdraw =
withdraw3) to HL's /exchange endpoint. The owner key signs in the browser (keystore/hl.ts); this
server only forwards the finished {action, signature, nonce} body verbatim. It holds no key and
cannot forge — it is a dumb, authenticated relay whose sole purpose is to give every money movement
ONE server-side origin/audit trail (the user's stated preference over the browser POSTing HL direct).

Mirror-image of routes/trade.py's agent-key path: that signs server-side with a trade-only key; this
never signs at all. Only money-movement action types are allowed through here — trades keep going
through the agent key, so this relay can't be used to place arbitrary orders."""
from __future__ import annotations

import logging

import requests

from app.core import error_log
from app.core.config import HL_API

_TIMEOUT = 20
_ALLOWED = {"usdSend", "withdraw3"}   # money-movement only; orders go via the agent-key path (trade.py)
log = logging.getLogger("hl_relay")


class RelayError(Exception):
    pass


def recover_signer(signed: dict) -> str | None:
    """Best-effort: recover the address that SIGNED this Fund/Withdraw action, so the caller can confirm it's
    one of their own wallets (routes/hl_relay.py) rather than trusting a client-asserted wallet_id. Uses
    Hyperliquid's OWN EIP-712 reconstruction (the hyperliquid SDK — the exact inverse of what the browser's
    @nktkas SDK signs), so a correctly-signed action always recovers to its true signer. Returns a lowercased
    address, or None on any unexpected shape — it must NEVER raise: a recovery miss falls back to a soft path,
    it can't be allowed to block a money movement that Hyperliquid itself will still validate."""
    try:
        from hyperliquid.utils.signing import (
            USD_SEND_SIGN_TYPES, WITHDRAW_SIGN_TYPES, recover_user_from_user_signed_action,
        )
        spec = {
            "usdSend": ("HyperliquidTransaction:UsdSend", USD_SEND_SIGN_TYPES),
            "withdraw3": ("HyperliquidTransaction:Withdraw", WITHDRAW_SIGN_TYPES),
        }
        action = signed.get("action") or {}
        sig = signed.get("signature")
        entry = spec.get(action.get("type"))
        if entry is None or not isinstance(sig, dict):
            return None
        primary_type, payload_types = entry
        # dict(action): the SDK mutates the action it's given (sets hyperliquidChain) — don't touch the
        # caller's dict, which is relayed to HL verbatim.
        addr = recover_user_from_user_signed_action(dict(action), sig, payload_types, primary_type, True)
        return addr.lower() if addr else None
    except Exception:   # noqa: BLE001 — any recovery failure is soft (see docstring)
        return None


def relay_action(account_id: int, signed: dict) -> dict:
    """Forward a browser-signed exchange action to Hyperliquid and return its response. Validates the
    envelope shape and the action-type allowlist first (this endpoint is only for Fund/Withdraw), then
    relays {action, signature, nonce} unchanged. Raises RelayError on a bad envelope, a disallowed
    action, an unreachable API, or an HL business error (status:"err")."""
    if not isinstance(signed, dict):
        raise RelayError("malformed signed action")
    action = signed.get("action")
    if not isinstance(action, dict) or "type" not in action:
        raise RelayError("malformed signed action: missing action.type")
    atype = action["type"]
    if atype not in _ALLOWED:
        raise RelayError(f"action type '{atype}' is not allowed through this relay")
    sig = signed.get("signature")
    if not isinstance(sig, dict) or not {"r", "s", "v"} <= set(sig.keys()):
        raise RelayError("missing or malformed signature")

    body = {"action": action, "signature": sig, "nonce": signed.get("nonce")}
    log.info("relay account=%s type=%s dest=%s amount=%s", account_id, atype,
             action.get("destination"), action.get("amount"))
    try:
        resp = requests.post(f"{HL_API}/exchange", json=body, timeout=_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except requests.exceptions.RequestException as e:
        error_log.record(e, event="hl_relay", category="network", account_id=account_id,
                         detail={"action_type": atype})
        raise RelayError(f"could not reach Hyperliquid: {e}") from e
    except ValueError as e:
        error_log.record(e, event="hl_relay", category="data", account_id=account_id,
                         detail={"action_type": atype})
        raise RelayError(f"malformed response from Hyperliquid: {e}") from e

    # HL reports business failures as status:"err" over HTTP 200 — surface them as errors, not successes.
    if isinstance(data, dict) and data.get("status") == "err":
        detail = data.get("response") or "Hyperliquid rejected the action"
        log.warning("relay account=%s type=%s rejected: %s", account_id, atype, detail)
        raise RelayError(str(detail))
    log.info("relay account=%s type=%s ok", account_id, atype)
    return data
