"""hl_meta.py — per-asset MAX LEVERAGE, read from Hyperliquid's `meta` info endpoint. The exchange is the
source of truth (each asset's `maxLeverage`), and it changes rarely, so we cache it in-memory with a long TTL
and refresh lazily. Keyless, self-contained public read — same pattern as hl_balance/hl_positions. Queried
across every perp dex we chart/trade (main crypto + xyz stock-perps + mkts index/commodity perps) so stock
and commodity perps get their (lower) caps too.

The trade UI reads this via GET /markets/leverage and uses it to cap the leverage slider per asset; if a coin
isn't present (HL unreachable, or a dex we didn't query), the client falls back to a safe default.
"""
from __future__ import annotations

import time

import requests

from app.core.config import HL_API

_TIMEOUT = 10
_TTL_SECS = 3600  # maxLeverage is near-static; an hour-stale cap is fine
_DEXES = ("", "xyz", "mkts")  # main + the stock/commodity/index perp dexes

_cache: dict[str, float] = {}
_cache_ts = 0.0


def _fetch() -> dict[str, float]:
    out: dict[str, float] = {}
    for dex in _DEXES:
        body: dict = {"type": "meta"}
        if dex:
            body["dex"] = dex
        try:
            resp = requests.post(f"{HL_API}/info", json=body, timeout=_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except (requests.exceptions.RequestException, ValueError):
            continue  # one dex failing shouldn't drop the others
        for asset in (data.get("universe") or []):
            name = asset.get("name")
            ml = asset.get("maxLeverage")
            if name and ml:
                out[name] = float(ml)  # e.g. "BTC" -> 40.0, "AAPL" -> 5.0
    return out


def max_leverage() -> dict[str, float]:
    """{coin: maxLeverage} across the perp dexes, cached ~1h. Returns the last good cache if HL is briefly
    unreachable; an empty dict only if we've never successfully fetched."""
    global _cache, _cache_ts
    now = time.time()
    if not _cache or now - _cache_ts > _TTL_SECS:
        fresh = _fetch()
        if fresh:
            _cache = fresh
            _cache_ts = now
    return _cache
