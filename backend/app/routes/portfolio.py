"""routes/portfolio.py — SQL-backed routes: ingested trade history + computed stats. Distinct domain
from routes/hyperliquid.py (which only ever does live reads, no local storage)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core.config import ACCOUNTS
from app.services.sql import ingest, queries

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


def _check_known(account: str) -> None:
    if account not in ACCOUNTS:
        raise HTTPException(status_code=404, detail=f"unknown account '{account}' (known: {', '.join(ACCOUNTS)})")


@router.post("/refresh")
def refresh() -> dict:
    """Pulls fresh HL fills (wallet-domain only) for every known account into sqlite. Strategy trade
    logs are a separate domain -- see POST /strategies/refresh."""
    return ingest.ingest_all_fills()


@router.get("/{account}/stats")
def stats(account: str) -> dict:
    _check_known(account)
    return queries.account_stats(account)


@router.get("/{account}/fills")
def fills(account: str, limit: int = Query(100, gt=0, le=2000)) -> list[dict]:
    _check_known(account)
    return queries.recent_fills(account, limit)


@router.get("/{account}/events")
def events(account: str, limit: int = Query(100, gt=0, le=2000)) -> list[dict]:
    _check_known(account)
    return queries.recent_bot_events(account, limit)


@router.get("/{account}/reconcile")
def reconcile(account: str, tolerance_secs: int = Query(300, gt=0, le=3600)) -> dict:
    _check_known(account)
    return queries.reconcile(account, tolerance_secs)
