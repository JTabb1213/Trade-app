"""routes/settings.py — account-level settings. Today just the trading-limits cap (the customizable
per-order safety cap on manual PERP trading -- see services/identity/settings.py's own docstring for
why this is account-wide, not per-wallet, and hl_trade.py for why it's perps-only: that's the only
order-placing code path this app has)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.routes.deps import get_current_account_id
from app.services.identity import settings as settings_service

router = APIRouter(prefix="/me/settings", tags=["settings"])


class TradingLimits(BaseModel):
    max_order_usd: float


@router.get("")
def get_settings(account_id: int = Depends(get_current_account_id)) -> dict:
    return settings_service.get_trading_limits(account_id)


@router.put("/trading-limits")
def update_trading_limits(body: TradingLimits,
                          account_id: int = Depends(get_current_account_id)) -> dict:
    """400 if the value is outside [Hyperliquid's $10 order minimum, this app's $100k sanity ceiling]."""
    try:
        return settings_service.set_max_order_usd(account_id, body.max_order_usd)
    except settings_service.SettingsError as e:
        raise HTTPException(status_code=400, detail=str(e))
