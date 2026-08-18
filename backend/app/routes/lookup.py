"""routes/lookup.py — the Wallet Lookup tab: type any public address, get its strategy subscription
(if any) + on-chain / HL-spot / HL-perp balances. Login-less and read-only (see services/
wallet_overview.py). Distinct from routes/wallets.py, which is the logged-in user's OWN saved wallets
behind a session; this one answers a one-off "what's up with this address" for any address."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.addresses import normalize_evm_address
from app.core.ratelimit import rate_limit
from app.services.lookup import wallet_overview
from app.services.hl import hl_activity, hl_portfolio

# Public + login-less: every call fans out to Hyperliquid + the Alchemy RPC, so an unthrottled caller can
# burn the Alchemy quota and get the server's IP rate-limited by HL. One shared limiter across all three
# lookup routes (they hit the same upstreams). Generous per-IP, since a real user clicks through a few.
router = APIRouter(prefix="/lookup", tags=["lookup"],
                   dependencies=[Depends(rate_limit("lookup", per_ip=(30, 60), overall=(300, 60)))])


def _valid_address(address: str) -> str:
    # Validate before we fan out to HL + the RPC, so a typo returns a clean 400 instead of three upstream
    # errors; canonical lowercase (shared with wallet storage + the collector).
    try:
        return normalize_evm_address(address)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("")
def lookup_wallet(address: str = Query(..., min_length=1)) -> dict:
    return wallet_overview.lookup(_valid_address(address))


@router.get("/history")
def wallet_history(address: str = Query(..., min_length=1)) -> dict:
    """Deposit-adjusted performance history (day/week/month/allTime) for the Robinhood-style chart.
    A single upstream (HL portfolio), so a failure here 502s the chart rather than fail-softing --
    the balances card (GET /lookup) is a separate request and stays up regardless."""
    addr = _valid_address(address)
    try:
        return hl_portfolio.get_history(addr)
    except hl_portfolio.HLBalanceError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/activity")
def wallet_activity(address: str = Query(..., min_length=1)) -> dict:
    """This wallet's real trading activity: round trips paired from HL fills (each with entry fee,
    exit fee, and funding over the hold), plus the NON-trade ledger (deposits/withdrawals/transfers).
    Fills are the core read -> 502 if unreachable; funding/ledger fail-soft inside the service."""
    addr = _valid_address(address)
    try:
        return hl_activity.get_activity(addr)
    except hl_activity.HLBalanceError as e:
        raise HTTPException(status_code=502, detail=str(e))
