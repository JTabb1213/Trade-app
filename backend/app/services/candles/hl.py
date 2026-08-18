"""hl.py — Hyperliquid candle source for the FORWARD feed of stocks/commodities (the `xyz` perp dex). Split of
responsibility: Databento supplies deep HISTORY (one-time backfill), HL supplies the real-time going-forward
bars (candleSnapshot, WITH volume) so the chart "grows like crypto" — HL's historical API is real-time where
Databento's lags ~a day for equities. Mirrors crypto's split (Binance history+forward, HL tip) except here
HL does forward too, because that's where the live stock/commodity perps are.

HL prices are the perp mid: for stocks ~equal to the underlying (~0.1% vs Databento), for commodities ~2% off
the COMEX front-month (perp-vs-futures basis) — a small seam where history meets forward. Symbols are
dex-qualified ('xyz:AAPL', 'xyz:GOLD'). candleSnapshot returns ≤5000 bars; the collector fetches from the
newest stored bar so normal gaps heal in one call.
"""
from __future__ import annotations

import time

import requests

from app.core.config import HL_API

_TIMEOUT = 15


def fetch_candles(hl_symbol: str, interval: str, start_ms: int, end_ms: int | None = None) -> list[tuple]:
    """(open_time_ms, o, h, l, c, v) rows for one HL coin/interval via candleSnapshot. HL candle fields:
    t=open ms, T=close ms, o/h/l/c, v=volume, n=trades."""
    end_ms = end_ms or int(time.time() * 1000)
    body = {"type": "candleSnapshot",
            "req": {"coin": hl_symbol, "interval": interval, "startTime": int(start_ms), "endTime": int(end_ms)}}
    resp = requests.post(f"{HL_API}/info", json=body, timeout=_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        return []
    return [(int(k["t"]), float(k["o"]), float(k["h"]), float(k["l"]), float(k["c"]), float(k["v"]))
            for k in data]
