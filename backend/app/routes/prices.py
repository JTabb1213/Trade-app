"""routes/prices.py — GET /prices: the live mid prices the collector (services/prices/collector.py) streams
from Hyperliquid into the shared store. PUBLIC (market data, no auth) so any tab — even login-less ones — can
show live prices. The UI polls this every few seconds; HL only refreshes allMids ~every 5s, so faster is
pointless. `?coins=BTC,ETH,SOL` narrows the payload to just what a view needs (the full set is ~945 markets).
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Query

from app.services.prices.store import PriceStore, make_store

router = APIRouter(tags=["prices"])

_store: PriceStore | None = None


def _get_store() -> PriceStore:
    # Lazy: created on first request, by which point config's .env (PRICE_REDIS_URL) is loaded, so we pick
    # the right store implementation (Redis vs in-memory) without any import-order fragility.
    global _store
    if _store is None:
        _store = make_store()
    return _store


@router.get("/prices")
def get_prices(
    coins: str | None = Query(default=None, description="comma-separated symbols, e.g. BTC,ETH,SOL"),
) -> dict:
    """{updated_at, age_secs, count, mids:{SYMBOL: "price"}}. age_secs lets the UI flag a stale feed (e.g.
    if the collector is down). Prices are HL's exact mid strings — no float rounding."""
    mids, updated_at = _get_store().get_mids()
    if coins:
        want = [c.strip() for c in coins.split(",") if c.strip()]
        mids = {c: mids[c] for c in want if c in mids}
    return {
        "updated_at": updated_at,
        "age_secs": round(time.time() - updated_at, 1) if updated_at else None,
        "count": len(mids),
        "mids": mids,
    }


@router.get("/prices/{coin}")
def get_price(coin: str) -> dict:
    """Single-symbol convenience. price is null if the symbol isn't in the feed."""
    mids, updated_at = _get_store().get_mids()
    px = mids.get(coin) or mids.get(coin.upper())
    return {
        "coin": coin,
        "price": px,
        "updated_at": updated_at,
        "age_secs": round(time.time() - updated_at, 1) if updated_at else None,
    }
