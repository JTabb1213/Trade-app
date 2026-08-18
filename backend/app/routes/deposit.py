"""routes/deposit.py — Deposit: gaslessly on-ramp Arbitrum USDC ONTO one of the user's OWN Hyperliquid
accounts (bridge_relay). The CUSTODY path, like Fund/Defund — uses a TRANSIENT owner key (pasted per
deposit, signs free EIP-2612 permits, never stored/logged), distinct from routes/trade.py (agent key).
Session-gated (routes/deps.py); shares the /wallets prefix (a deposit is a sub-resource of the wallet
being funded).

This is the "get money ONTO HL from Arbitrum" step. Moving money already ON HL between books is a
separate transfer (routes/transfers.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routes.deps import get_current_account_id
from app.services.identity import wallets as wallets_service
from app.services.onramp import hl_deposit
from app.services.portfolio import pending_transfers

router = APIRouter(prefix="/wallets", tags=["deposit"])


class PrepareRequest(BaseModel):
    amount_usd: float = Field(gt=0)        # FULL spend; the flat skim fee comes out of this


class PermitSig(BaseModel):
    r: str = Field(min_length=1)           # 0x-hex
    s: str = Field(min_length=1)           # 0x-hex
    v: int


class SubmitRequest(BaseModel):
    amount_usd: float = Field(gt=0)
    deadline: int                          # the permit deadline the browser signed
    need_setup: bool
    setup_sig: PermitSig | None = None     # present only on the wallet's first-ever deposit
    bridge_sig: PermitSig


@router.post("/{wallet_id}/deposit/prepare")
def deposit_prepare(wallet_id: int, body: PrepareRequest,
                    account_id: int = Depends(get_current_account_id)) -> dict:
    """Step 1 of a browser-signed deposit: return the nonce / DOMAIN_SEPARATOR / fee split / spender
    addresses the browser needs to build + sign the EIP-2612 permits itself. No owner key, no signing.
    404 not your wallet · 400 below the $5 minimum / not enough USDC · 503 deposits not configured."""
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        return hl_deposit.prepare_deposit(wallet["address"], body.amount_usd)
    except hl_deposit.DepositUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except hl_deposit.DepositError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{wallet_id}/deposit/submit")
def deposit_submit(wallet_id: int, body: SubmitRequest,
                   account_id: int = Depends(get_current_account_id)) -> dict:
    """Step 2 of a browser-signed deposit: relay the browser-signed permits on-chain via the relayer key.
    The owner key never reaches this server — only the signatures do. 404 not your wallet · 400 stale
    plan / below the $5 minimum / chain rejection · 503 deposits not configured."""
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    setup_sig = ({"r": body.setup_sig.r, "s": body.setup_sig.s, "v": body.setup_sig.v}
                 if body.setup_sig is not None else None)
    bridge_sig = {"r": body.bridge_sig.r, "s": body.bridge_sig.s, "v": body.bridge_sig.v}
    try:
        result = hl_deposit.submit_deposit(wallet["address"], body.amount_usd, body.deadline,
                                           body.need_setup, setup_sig, bridge_sig)
    except hl_deposit.DepositUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except hl_deposit.DepositError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # The permit landed on-chain, but Hyperliquid's own bridge still takes real time to credit it -- track
    # that window as "pending" (services/portfolio/pending_transfers.py) rather than letting the money just
    # vanish from the displayed total until the next collector cycle notices it.
    pending_transfers.create_pending(wallet["address"], "deposit", result["deposited_usd"])
    _reconcile_after_transfer(wallet["address"])
    return result


def _reconcile_after_transfer(address: str) -> None:
    """Kick an immediate, bounded reconcile right after a deposit/withdraw is submitted, so the pending
    tracker starts watching for the real settlement event right away (mirrors routes/trade.py's
    _reconcile_after_trade). The actual on-chain/bridge settlement still takes its own time regardless."""
    import threading

    from app.services.portfolio import collector
    t = threading.Thread(target=collector.reconcile_address_now, args=(address,),
                         kwargs={"force_activity": True}, daemon=True)
    t.start()
    t.join(timeout=6.0)
