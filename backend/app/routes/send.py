"""routes/send.py — Send: gaslessly move Arbitrum USDC from one of the user's OWN sub-account wallets to any
external Arbitrum address (EIP-3009 transferWithAuthorization). The CUSTODY path, like Deposit — uses a
TRANSIENT owner key that signs a free authorization in the BROWSER and never reaches this server (only the
signature does). Session-gated (routes/deps.py); shares the /wallets prefix (a send is a sub-resource of the
wallet it moves cash out of). Two-step prepare/submit mirrors routes/deposit.py."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routes.deps import get_current_account_id
from app.services.identity import wallets as wallets_service
from app.services.onramp import hl_send

router = APIRouter(prefix="/wallets", tags=["send"])


class PrepareRequest(BaseModel):
    to: str = Field(min_length=1)          # recipient Arbitrum address
    amount_usd: float = Field(gt=0)


class AuthSig(BaseModel):
    r: str = Field(min_length=1)           # 0x-hex
    s: str = Field(min_length=1)           # 0x-hex
    v: int


class SubmitRequest(BaseModel):
    to: str = Field(min_length=1)
    amount_usd: float = Field(gt=0)
    valid_after: int
    valid_before: int
    nonce_recipient: str = Field(min_length=1)   # the two 32-byte authorization nonces the browser signed
    nonce_fee: str = Field(min_length=1)
    sig_recipient: AuthSig                        # authorizes (amount − fee) → recipient
    sig_fee: AuthSig                              # authorizes fee → bridge contract


@router.post("/{wallet_id}/send/prepare")
def send_prepare(wallet_id: int, body: PrepareRequest,
                 account_id: int = Depends(get_current_account_id)) -> dict:
    """Step 1: return the EIP-712 domain / authorization nonce / validity window / amount the browser needs
    to sign the EIP-3009 authorization itself. No owner key, no signing. 404 not your wallet · 400 bad
    recipient / not enough USDC · 503 sends not configured."""
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        return hl_send.prepare_send(wallet["address"], body.to, body.amount_usd)
    except hl_send.SendUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except hl_send.SendError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{wallet_id}/send/submit")
def send_submit(wallet_id: int, body: SubmitRequest,
                account_id: int = Depends(get_current_account_id)) -> dict:
    """Step 2: relay the browser-signed authorization on-chain via the relayer key (which pays the gas). The
    owner key never reaches this server — only the signature does. 404 not your wallet · 400 stale plan /
    not enough USDC / chain rejection · 503 sends not configured."""
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    sig_recipient = {"r": body.sig_recipient.r, "s": body.sig_recipient.s, "v": body.sig_recipient.v}
    sig_fee = {"r": body.sig_fee.r, "s": body.sig_fee.s, "v": body.sig_fee.v}
    try:
        return hl_send.submit_send(wallet["address"], body.to, body.amount_usd,
                                   body.valid_after, body.valid_before,
                                   body.nonce_recipient, body.nonce_fee, sig_recipient, sig_fee)
    except hl_send.SendUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except hl_send.SendError as e:
        raise HTTPException(status_code=400, detail=str(e))
