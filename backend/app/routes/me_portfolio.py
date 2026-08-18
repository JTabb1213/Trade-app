"""routes/me_portfolio.py — the logged-in account's AGGREGATE portfolio: the grand total across every
wallet it owns (hero + per-wallet bars) and the summed value curve for the Robinhood-style chart. Session-
gated (routes/deps.py). Reads the LOCAL snapshot mirror (services/portfolio) written by the
aa-portfolio-collector service — never HL per request. Single-wallet drill-down reuses the existing
/lookup/history + /wallets/{id}/... routes, so nothing here duplicates the per-wallet view.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.routes.deps import get_current_account_id
from app.services.portfolio import aggregate

router = APIRouter(prefix="/me/portfolio", tags=["me-portfolio"])


@router.get("")
def overview(account_id: int = Depends(get_current_account_id)) -> dict:
    """{total, updated_at, priced_through, sub_accounts:[{...wallets:[{value, breakdown, unpriced}]}]} — the
    hero number + per-book, per-wallet bars, each wallet marked LIVE from its holdings ledger on this read."""
    return aggregate.account_overview(account_id)


@router.get("/holdings")
def holdings(account_id: int = Depends(get_current_account_id)) -> dict:
    """{wallets:[{wallet_id, label, address, sub_account, cash, coins, perps, total, holdings:[per-asset
    line]}]} — every wallet's ledger marked LIVE per-asset (Cash / Coins / Perps), for the domain drill-down.
    Fast local read (holdings ledger × live mids), no HL call."""
    return aggregate.account_holdings(account_id)


@router.get("/history")
def history(range: str = Query("1M"), account_id: int = Depends(get_current_account_id)) -> dict:
    """{range, interval_ms, count, points:[[ts_ms, total_value], ...]} — the summed value curve."""
    rng = range.upper()
    if rng not in aggregate.RANGES:
        raise HTTPException(status_code=400,
                             detail=f"unknown range {range!r}; use {list(aggregate.RANGES)}")
    return aggregate.account_history(account_id, rng)


@router.get("/pnl")
def pnl(range: str = Query("1M"), scope: str = Query("combined"),
        account_id: int = Depends(get_current_account_id)) -> dict:
    """{range, window, scope, count, points:[[ts_ms, pnl], ...]} — DEPOSIT-ADJUSTED PnL over time (HL's
    pnlHistory, cached locally; deposits/withdrawals don't move it). scope='combined' (spot+perp, default —
    the account-wide hero) or 'perp' (perp dexes only — the Perps-domain chart)."""
    rng = range.upper()
    if rng not in aggregate.RANGES:
        raise HTTPException(status_code=400,
                             detail=f"unknown range {range!r}; use {list(aggregate.RANGES)}")
    if scope not in ("combined", "perp"):
        raise HTTPException(status_code=400, detail="scope must be 'combined' or 'perp'")
    return aggregate.account_pnl(account_id, rng, scope)
