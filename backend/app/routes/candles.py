"""routes/candles.py — GET /candles: historical OHLCV for the chart, read from the local SQLite store
(services/candles) backfilled from Binance and (later) extended forward from HL. PUBLIC (market data, no
auth). A `range` maps to the interval + depth the Robinhood-style ranges use; the live feed (GET /prices)
animates the newest bar on top of this. Fast because it's a local indexed read — never HL per request.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.hl import hl_meta
from app.services.candles.db import get_conn, read_candles
from app.services.candles.symbols import SYMBOLS, category

router = APIRouter(tags=["candles"])

# range -> (stored interval, number of candles). Each range aims for a DENSE bar count (~150-750) so candles
# pack like Hyperliquid's, not a sparse handful spread across the width. 1M uses HOURLY (744 bars) rather
# than daily (only 31) — daily left big gaps between candles that read as a broken/"spotty" chart.
# 1D=5m · 1W=1h · 1M=1h · 6M/1Y=1d · 5Y=1w · MAX=2w.
_RANGE = {
    "1D": ("5m", 288),
    "1W": ("1h", 168),
    "1M": ("1h", 744),
    "6M": ("1d", 183),
    "1Y": ("1d", 366),
    "5Y": ("1w", 260),
    "MAX": ("2w", 1000),
}


@router.get("/symbols")
def get_symbols() -> dict:
    """The chart's symbol list: every coin that actually has candles in the store, with its live-feed (hl)
    symbol. Coins whose backfill failed (not on Binance) simply won't appear here."""
    conn = get_conn()
    try:
        have = {r["symbol"] for r in conn.execute("SELECT DISTINCT symbol FROM candle")}
    finally:
        conn.close()
    return {"symbols": [{"canonical": k, "hl": v["hl"] or k, "category": category(k)}
                        for k, v in SYMBOLS.items() if k in have]}


@router.get("/markets/leverage")
def get_leverage() -> dict:
    """{leverage: {coin: maxLeverage}} — HL's per-asset max leverage (cached ~1h). The trade UI caps its
    leverage slider with this; it falls back to a client-side default for any coin not listed."""
    return {"leverage": hl_meta.max_leverage()}


@router.get("/candles")
def get_candles(symbol: str = Query(...), range: str = Query("1D")) -> dict:
    """{symbol, range, interval, count, candles:[{open_time, open, high, low, close, volume}]} oldest→newest."""
    canonical = symbol.upper()
    if canonical not in SYMBOLS:
        raise HTTPException(status_code=404, detail=f"unknown symbol {symbol!r}; known: {list(SYMBOLS)}")
    rng = range.upper()
    if rng not in _RANGE:
        raise HTTPException(status_code=400, detail=f"unknown range {range!r}; use {list(_RANGE)}")
    interval, limit = _RANGE[rng]
    conn = get_conn()
    try:
        candles = read_candles(conn, canonical, interval, limit=limit)
    finally:
        conn.close()
    return {"symbol": canonical, "range": rng, "interval": interval,
            "count": len(candles), "candles": candles}
