"""binance.py — Binance klines fetch + normalization, SHARED by the one-time backfill and the forward
collector. Using one source for both means historical and going-forward candles never seam. Prices are
scaled to the canonical (HL) scale here (symbols.py `scale`); volume is left as-is. Futures klines by
default (matches HL's perp); spot via the per-symbol `source`.
"""
from __future__ import annotations

import time

import requests

_FUTURES = "https://fapi.binance.com/fapi/v1/klines"
_SPOT = "https://api.binance.com/api/v3/klines"
_LIMIT = 1000   # safe for both futures (max 1500) and spot (max 1000)

# interval -> (Binance interval string, COLD-START depth in ms used when a table is empty). 2w is DERIVED
# (rollup.py), never fetched — Binance has no 2w interval.
INTERVALS: dict[str, tuple[str, int]] = {
    "5m": ("5m", 30 * 86_400_000),     # last 30 days
    "1h": ("1h", 180 * 86_400_000),    # last 180 days
    "1d": ("1d", 3650 * 86_400_000),   # ~10y (Binance clamps to listing)
    "1w": ("1w", 3650 * 86_400_000),   # full
}


def fetch_klines(cfg: dict, interval: str, start_ms: int) -> list[tuple]:
    """Page Binance klines from start_ms to now, returning normalized (open_time, o, h, l, c, v) rows on the
    canonical scale. kline = [openTime, O, H, L, C, V, closeTime, ...]; scale applies to prices, not volume."""
    binance_interval = INTERVALS[interval][0]
    url = _FUTURES if cfg["source"] == "futures" else _SPOT
    scale = cfg["scale"]
    out: list[tuple] = []
    cursor = start_ms
    now = int(time.time() * 1000)
    while cursor < now:
        resp = requests.get(url, params={"symbol": cfg["binance"], "interval": binance_interval,
                                         "startTime": cursor, "limit": _LIMIT}, timeout=20)
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        for k in batch:
            out.append((k[0], float(k[1]) * scale, float(k[2]) * scale,
                        float(k[3]) * scale, float(k[4]) * scale, float(k[5])))
        if len(batch) < _LIMIT:
            break
        cursor = batch[-1][0] + 1   # next page just after the last candle's open
    return out
