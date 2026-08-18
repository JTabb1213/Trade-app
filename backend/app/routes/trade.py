"""routes/trade.py — trade-AUTHORITY and trading actions for a logged-in user's wallet: enable/disable
trading (attach an HL agent key), read live positions, place a market order, close a position. Split
out of routes/wallets.py so wallet LIFECYCLE (add/list/delete/balance) and money-MOVING order placement
live in separate files -- anyone auditing "what can place a real order" finds it all here.

Shares the `/wallets` prefix on purpose: positions and orders genuinely ARE sub-resources of a wallet
(idiomatic REST, like /users/{id}/posts), so the URLs are unchanged from before the split -- only the
code moved. Every route still requires a valid session (routes/deps.py) and every action is scoped to a
wallet the caller owns (wallets_service.get_wallet / get_trade_key do the ownership check).

The stored key is an AGENT key: trade-only, cannot withdraw or transfer (proven in
db/verify_hl_transfer_mechanics.py). Design: db/PASTE_KEY_FLOW.md."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routes.deps import get_current_account_id
from app.services.hl import hl_agent, hl_positions, hl_trade
from app.services.identity import crypto, settings as settings_service
from app.services.identity import wallets as wallets_service

router = APIRouter(prefix="/wallets", tags=["trade"])


class TradeKey(BaseModel):
    agent_key: str = Field(min_length=1)


class OrderRequest(BaseModel):
    dex: str = ""   # "" = HL's main dex (crypto), "xyz" = the stock-perp builder dex
    coin: str = Field(min_length=1)
    side: str = Field(pattern="^(buy|sell)$")
    notional_usd: float = Field(gt=0)
    leverage: int = Field(default=2, ge=1, le=50)
    isolated: bool = True
    slippage: float = Field(default=0.02, gt=0, le=0.5)


class CloseRequest(BaseModel):
    dex: str = ""
    coin: str = Field(min_length=1)
    slippage: float = Field(default=0.02, gt=0, le=0.5)


@router.post("/{wallet_id}/trade-key")
def set_trade_key(wallet_id: int, body: TradeKey,
                  account_id: int = Depends(get_current_account_id)) -> dict:
    """Enable trading on a wallet by attaching a validated HL AGENT key (trade-only, can't withdraw).
    404 unknown wallet · 400 bad/expired/unapproved key · 500 server missing ACCOUNTS_DB_MASTER_KEY."""
    try:
        return wallets_service.set_trade_key(account_id, wallet_id, body.agent_key)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except hl_agent.AgentValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except crypto.CryptoError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{wallet_id}/trade-key")
def remove_trade_key(wallet_id: int, account_id: int = Depends(get_current_account_id)) -> dict:
    """Disable trading on a wallet (clear its stored agent key). Idempotent."""
    try:
        return wallets_service.remove_trade_key(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{wallet_id}/positions")
def list_positions(wallet_id: int, account_id: int = Depends(get_current_account_id)) -> dict:
    """Live open positions for this wallet, across every dex it might hold on. Keyless read -- works
    even if trading isn't enabled yet."""
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        return hl_positions.get_positions(wallet["address"])
    except hl_positions.HLPositionsError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.post("/{wallet_id}/orders")
def place_order(wallet_id: int, body: OrderRequest,
                account_id: int = Depends(get_current_account_id)) -> dict:
    """Place a market order using the wallet's stored agent key. 404 unknown wallet · 400 trading not
    enabled / bad order (below HL's minimum, over the app's safety cap, HL rejection)."""
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
        agent_key = wallets_service.get_trade_key(account_id, wallet_id)
    except wallets_service.TradeNotEnabledError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    cap = settings_service.get_trading_limits(account_id)["max_order_usd"]
    try:
        result = hl_trade.place_market_order(wallet["address"], agent_key, body.dex, body.coin,
                                             body.side, body.notional_usd, body.leverage,
                                             body.isolated, body.slippage, max_notional_usd=cap)
    except hl_trade.TradeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _reconcile_after_trade(wallet["address"])
    return result


@router.post("/{wallet_id}/positions/close")
def close_wallet_position(wallet_id: int, body: CloseRequest,
                          account_id: int = Depends(get_current_account_id)) -> dict:
    """Fully close (reduce-only) a position using the wallet's stored agent key."""
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
        agent_key = wallets_service.get_trade_key(account_id, wallet_id)
    except wallets_service.TradeNotEnabledError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    try:
        result = hl_trade.close_position(wallet["address"], agent_key, body.dex, body.coin, body.slippage)
    except hl_trade.TradeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _reconcile_after_trade(wallet["address"])
    return result


def _reconcile_after_trade(address: str) -> None:
    """After a fill, immediately reconcile this address's holdings + activity so the new position and trade
    show up INSTANTLY (Perps tile + Markets position/history) instead of on the next collector cycle. Bounded +
    best-effort: waits briefly for the fast case, then lets it finish in the background; never blocks or fails
    the order response (the order already went through)."""
    import threading

    from app.services.portfolio import collector
    t = threading.Thread(target=collector.reconcile_address_now, args=(address,),
                         kwargs={"force_activity": True}, daemon=True)
    t.start()
    t.join(timeout=6.0)
