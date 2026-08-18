"""routes/me_activity.py — the logged-in account's trading ACTIVITY, served from the LOCAL activity mirror
(portfolio.db, filled by the aa-portfolio-collector) instead of a live Hyperliquid call per view. Two shapes:
one coin across all your wallets (the asset chart page's Position + Trade history), or one owned wallet's full
activity (the Wallets-tab detail). Session-gated (routes/deps.py). Distinct from routes/lookup.py's
/lookup/activity, which reads any address LIVE from HL for the login-less Wallet Lookup tab.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.addresses import normalize_evm_address
from app.routes.deps import get_current_account_id
from app.services.portfolio import activity

router = APIRouter(prefix="/me/activity", tags=["me-activity"])


@router.get("")
def my_activity(coin: str | None = Query(None), address: str | None = Query(None),
                account_id: int = Depends(get_current_account_id)) -> dict:
    """?coin=SOL → {coin, open_positions, round_trips} across every wallet you own (asset chart page).
    ?address=0x… → that owned wallet's full activity {round_trips, open_positions, transfers, totals}
    (Wallets-tab detail). Exactly one of coin/address is required."""
    if address is not None:
        try:
            addr = normalize_evm_address(address)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        try:
            return activity.wallet_activity(account_id, addr)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
    if coin is not None and coin.strip():
        return activity.account_coin_activity(account_id, coin)
    raise HTTPException(status_code=400, detail="pass either ?coin= or ?address=")
