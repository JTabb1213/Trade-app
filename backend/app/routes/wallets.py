"""routes/wallets.py — the logged-in user's own wallets: add by address, list, delete, view live
balance. Every route requires a valid session (see routes/deps.py). Distinct from routes/hyperliquid.py
(the ops dashboard's hardcoded ACCOUNTS registry, no login) and routes/portfolio.py (SQL-ingested
fills for that same registry) -- this is the new self-service subsystem from ACCOUNTS_DESIGN.md.

Wallet LIFECYCLE only. Trade AUTHORITY + trading actions (enable trading, positions, orders, close)
live in routes/trade.py -- same /wallets/{id}/... URL space (they're sub-resources of a wallet), split
into their own file so money-moving order placement isn't mixed in with wallet CRUD."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routes.deps import get_current_account_id
from app.services.hl import hl_balance
from app.services.identity import wallets as wallets_service
from app.services.onramp import alchemy_notify

router = APIRouter(prefix="/wallets", tags=["wallets"])

_SUPPORTED_BALANCE_VENUES = {"hyperliquid"}


class NewWallet(BaseModel):
    venue: str = Field(min_length=1)
    address: str = Field(min_length=1)
    chain: str | None = None
    label: str | None = None
    sub_account_id: int | None = None   # None -> the default 'Main' book


class MoveWallet(BaseModel):
    sub_account_id: int


@router.get("")
def list_wallets(account_id: int = Depends(get_current_account_id)) -> list[dict]:
    return wallets_service.list_wallets(account_id)


@router.post("")
def add_wallet(body: NewWallet, account_id: int = Depends(get_current_account_id)) -> dict:
    try:
        wallet = wallets_service.add_wallet(account_id, body.venue, body.address, body.chain,
                                            body.label, body.sub_account_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=409, detail=str(e))
    _reconcile_new_wallet(wallet)
    _register_with_alchemy(wallet)
    return wallet


def _reconcile_new_wallet(wallet: dict) -> None:
    """Kick an on-demand portfolio reconcile for a just-added wallet so its value shows INSTANTLY (the moment
    the caller re-reads /me/portfolio) instead of only on the background collector's next cycle. Bounded +
    best-effort: wait briefly for the common fast case, then let it finish in the background if HL is slow.
    Never blocks the add and never raises — the wallet is already saved regardless."""
    if wallet.get("venue") != "hyperliquid" or not wallet.get("address"):
        return
    import threading

    from app.services.portfolio import collector
    t = threading.Thread(target=collector.reconcile_address_now, args=(wallet["address"],), daemon=True)
    t.start()
    t.join(timeout=8.0)   # instant when HL responds quickly; otherwise the collector picks it up next cycle


def _register_with_alchemy(wallet: dict) -> None:
    """Auto-sync: add this wallet's address to the Alchemy Address Activity webhook (services/onramp/
    alchemy_notify.py) so it gets instant on-chain balance updates without a manual dashboard step.
    Fail-soft and a no-op if Alchemy auto-sync isn't configured — the wallet is already saved regardless."""
    if wallet.get("venue") != "hyperliquid" or not wallet.get("address"):
        return
    alchemy_notify.add_address(wallet["address"])


@router.post("/{wallet_id}/move")
def move_wallet(wallet_id: int, body: MoveWallet,
                account_id: int = Depends(get_current_account_id)) -> dict:
    """Move a wallet into a different book (sub_account) under the same account. 404 if the wallet or
    the target book doesn't belong to the caller."""
    try:
        return wallets_service.move_wallet(account_id, wallet_id, body.sub_account_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{wallet_id}")
def delete_wallet(wallet_id: int, account_id: int = Depends(get_current_account_id)) -> dict:
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)   # captured before delete, for Alchemy below
        wallets_service.delete_wallet(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    _deregister_if_orphaned(wallet)
    return {"ok": True}


def _deregister_if_orphaned(wallet: dict) -> None:
    """Auto-sync the other direction: after a delete, unregister this address from the Alchemy webhook
    ONLY if no other active wallet row (any book, any account) still references it — addresses are tracked
    address-domain-wide (wallets_service.all_hl_addresses's own docstring), so the same address can be
    shared across multiple wallet rows; removing it early would cut off updates someone else still needs.
    Fail-soft and never blocks the delete, which already succeeded."""
    if wallet.get("venue") != "hyperliquid" or not wallet.get("address"):
        return
    still_tracked = {a.lower() for a in wallets_service.all_hl_addresses()}
    if wallet["address"].lower() not in still_tracked:
        alchemy_notify.remove_address(wallet["address"])


@router.get("/{wallet_id}/balance")
def get_balance(wallet_id: int, account_id: int = Depends(get_current_account_id)) -> dict:
    try:
        wallet = wallets_service.get_wallet(account_id, wallet_id)
    except wallets_service.WalletError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if wallet["venue"] not in _SUPPORTED_BALANCE_VENUES:
        raise HTTPException(status_code=400,
                             detail=f"balance lookups aren't supported for venue '{wallet['venue']}' yet")
    try:
        return hl_balance.get_spot_balances(wallet["address"])
    except hl_balance.HLBalanceError as e:
        raise HTTPException(status_code=502, detail=str(e))
