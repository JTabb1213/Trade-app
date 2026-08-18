"""routes/funding.py — GET /funding: current HOURLY funding rates per HL perp (public market data, no auth,
like /prices). allMids doesn't carry funding, so this is a separate cached read (services/prices/funding.py).
`?coins=BTC,ETH` narrows the payload; keys match the /prices feed exactly (bare 'BTC', dex-qualified
'xyz:AAPL'), so the UI looks funding up by the same key it uses for the mid. Rate is a decimal per hour;
positive = longs pay shorts, negative = shorts pay longs.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Query

from app.services.prices import funding as funding_svc

router = APIRouter(tags=["funding"])


@router.get("/funding")
def get_funding(
    coins: str | None = Query(default=None, description="comma-separated HL keys, e.g. BTC,ETH,xyz:AAPL"),
) -> dict:
    """{updated_at, age_secs, count, funding:{SYMBOL: hourly_rate}}. hourly_rate is a decimal (0.0000125 =
    0.00125%/hr); sign tells direction. Symbols absent from the map have no funding (not a perp)."""
    data, updated_at = funding_svc.get_funding()
    if coins:
        want = [c.strip() for c in coins.split(",") if c.strip()]
        data = {c: data[c] for c in want if c in data}
    return {
        "updated_at": updated_at,
        "age_secs": round(time.time() - updated_at, 1) if updated_at else None,
        "count": len(data),
        "funding": data,
    }


@router.get("/funding/{coin}")
def get_one(coin: str) -> dict:
    """Single-symbol convenience. funding is null if the symbol isn't a perp / isn't in the feed."""
    data, updated_at = funding_svc.get_funding()
    rate = data.get(coin)
    if rate is None:
        rate = data.get(coin.upper())
    return {"coin": coin, "funding": rate, "updated_at": updated_at}
