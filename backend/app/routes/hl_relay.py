"""routes/hl_relay.py — POST /hl/relay: forward a browser-signed Hyperliquid money-movement action
(Fund = usdSend, Withdraw = withdraw3) to Hyperliquid. Session-gated. The owner key never reaches this
server — the browser signs and we relay only the signature, so every money movement has one auditable
server-side origin (routing it here instead of the browser POSTing HL directly is the user's choice).
Trades keep their own agent-key path (routes/trade.py); this relay's allowlist rejects order actions."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.routes.deps import get_current_account_id
from app.services.hl import hl_relay
from app.services.identity import wallets as wallets_service
from app.services.portfolio import pending_transfers

router = APIRouter(prefix="/hl", tags=["hl-relay"])


class RelayBody(BaseModel):
    signed_action: dict   # the browser's {action, signature, nonce}, relayed to HL verbatim
    # Fallback pending-transfer attribution ONLY when the signer can't be recovered from the signature
    # (the normal path derives the wallet from the signer itself — see below). 'Fund' (usdSend, HL-internal)
    # ignores this; omitting it just skips tracking.
    wallet_id: int | None = None


def _owned_addresses(account_id: int) -> set[str]:
    return {w["address"].lower() for w in wallets_service.list_wallets(account_id) if w.get("address")}


@router.post("/relay")
def relay(body: RelayBody, account_id: int = Depends(get_current_account_id)) -> dict:
    """Relay a browser-signed Fund/Withdraw action. 403 if the action wasn't signed by one of the caller's
    own wallets; 400 on a bad envelope, a disallowed action type, an unreachable Hyperliquid, or an HL
    rejection."""
    # Bind the action to the caller: recover who actually SIGNED it and require it be one of their wallets,
    # rather than trusting an asserted wallet_id (which the signature can't be repurposed for anyway, but the
    # audit trail + attribution should be self-attesting). Recovery is best-effort — if it can't (an
    # unexpected shape), we fall through rather than block a money movement HL itself still validates.
    signer = hl_relay.recover_signer(body.signed_action)
    if signer is not None and signer not in _owned_addresses(account_id):
        raise HTTPException(status_code=403, detail="this action wasn't signed by one of your wallets")

    try:
        result = hl_relay.relay_action(account_id, body.signed_action)
    except hl_relay.RelayError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 'Fund' (usdSend) settles atomically inside HL's own ledger -- nothing to track. 'Withdraw' (withdraw3)
    # is the real Arbitrum-bound bridge leg, so it gets the same pending treatment as a Deposit. Attribute it
    # to the RECOVERED signer (self-attesting); fall back to the asserted wallet_id only if recovery missed.
    action = body.signed_action.get("action") or {}
    if action.get("type") == "withdraw3":
        address = signer
        if address is None and body.wallet_id is not None:
            try:
                address = wallets_service.get_wallet(account_id, body.wallet_id)["address"]
            except wallets_service.WalletError:
                address = None   # bad/foreign wallet_id just skips tracking; the withdraw already succeeded
        if address is not None:
            pending_transfers.create_pending(address, "withdraw", float(action.get("amount", 0) or 0))
            _reconcile_after_transfer(address)
    return result


def _reconcile_after_transfer(address: str) -> None:
    """Kick an immediate, bounded reconcile right after a withdraw is relayed, so the pending tracker
    starts watching for the real settlement event right away (mirrors routes/trade.py's
    _reconcile_after_trade). The actual bridge settlement still takes its own time regardless."""
    import threading

    from app.services.portfolio import collector
    t = threading.Thread(target=collector.reconcile_address_now, args=(address,),
                         kwargs={"force_activity": True}, daemon=True)
    t.start()
    t.join(timeout=6.0)
