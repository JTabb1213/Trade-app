"""routes/strategies.py — the Strategies tab: modelled per-strategy performance (the edge), distinct
from routes/portfolio.py (a wallet's real fills). Thin HTTP layer over sql/strategy_metrics.py."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core.config import ACCOUNTS, STRATEGY_TRADE_LOGS
from app.services.lookup import subscriptions
from app.services.sql import ingest, strategy_metrics

router = APIRouter(prefix="/strategies", tags=["strategies"])

# STEP-ONE SCOPE: show only the 4 CURRENTLY-LIVE bots (app/bots/ clones on accounts.db). The older
# live_strategies hl_* production bots (ACCOUNTS) are retired -- their services are stopped/disabled
# and their logs no longer update -- so they're intentionally left OUT of the dashboard's list. Add
# `list(ACCOUNTS) +` back here to resurface them if ever needed; ACCOUNTS stays imported for the
# still-live wallet/portfolio domain (routes/portfolio.py).
_STRATEGIES = list(STRATEGY_TRADE_LOGS)


@router.post("/refresh")
def refresh() -> dict:
    """Pulls fresh trade logs (strategy-domain only) for every known strategy into sqlite. Real
    wallet fills are a separate domain -- see POST /portfolio/refresh."""
    return ingest.ingest_all_events()


def _validate_window(window: str) -> str:
    if window not in strategy_metrics.WINDOWS:
        raise HTTPException(
            status_code=422,
            detail=f"unknown window '{window}' (known: {', '.join(strategy_metrics.WINDOWS)})",
        )
    return window


@router.get("")
def list_strategies(
    cost_pct: float | None = Query(None, ge=0, le=5), window: str = Query("all"),
    since: str | None = Query(None, description="only trades on/after this date (YYYY-MM-DD or ISO datetime)"),
) -> list[dict]:
    rows = strategy_metrics.all_strategy_metrics(_STRATEGIES, cost_pct, _validate_window(window), since)
    # enrich with the LIVE account count (accounts.db) -- performance is measured from the detector
    # log (analytics.db); "how many accounts trade this" is a separate, live fact. One batched read.
    counts = subscriptions.active_account_counts()
    for r in rows:
        r["active_accounts"] = counts.get(r["strategy"], 0)
    return rows


@router.get("/{strategy}")
def get_strategy(
    strategy: str, cost_pct: float | None = Query(None, ge=0, le=5), window: str = Query("all"),
    since: str | None = Query(None, description="only trades on/after this date (YYYY-MM-DD or ISO datetime)"),
) -> dict:
    if strategy not in _STRATEGIES:
        raise HTTPException(status_code=404, detail=f"unknown strategy '{strategy}' (known: {', '.join(_STRATEGIES)})")
    m = strategy_metrics.strategy_metrics(strategy, cost_pct, _validate_window(window), since)
    m["active_accounts"] = subscriptions.active_account_count(strategy)
    return m