"""funding.py — current HOURLY funding rates per HL perp, cached. The live price feed (allMids) carries ONLY
mids, never funding, so this makes a separate, cheap POST /info `metaAndAssetCtxs` read (one per perp dex)
and caches it. Funding only changes once an hour, so a 60s TTL keeps HL's REST budget tiny no matter how many
users poll. Keyed the SAME way as the price feed — bare for the main dex ('BTC'), dex-qualified for builder
dexes ('xyz:AAPL') — so a caller looks funding up by the exact key it uses for the mid.

The rate is HL's hourly funding as a decimal (e.g. 0.0000125 = 0.00125%/hr). Sign convention: POSITIVE = longs
pay shorts (a cost to hold a long); NEGATIVE = shorts pay longs. Only perps have funding; anything not in the
map (spot, a non-perp symbol) simply has no rate.
"""
from __future__ import annotations

import threading
import time

import requests

from app.core.config import HL_API

_DEXES = ("", "xyz", "mkts")   # main (crypto) + builder dexes (stocks/commodities/indices), as the price collector
_TTL = 60
_TIMEOUT = 10

_lock = threading.Lock()
_cache: dict = {"ts": 0.0, "data": {}}


def _fetch() -> dict[str, float]:
    """One POST /info metaAndAssetCtxs per dex; map universe[i].name -> assetCtxs[i].funding. A dex that
    errors is skipped (must not blank the others)."""
    out: dict[str, float] = {}
    for dex in _DEXES:
        body: dict = {"type": "metaAndAssetCtxs"}
        if dex:
            body["dex"] = dex
        try:
            resp = requests.post(f"{HL_API}/info", json=body, timeout=_TIMEOUT)
            resp.raise_for_status()
            meta, ctxs = resp.json()
        except (requests.exceptions.RequestException, ValueError, TypeError):
            continue
        universe = (meta or {}).get("universe", [])
        for u, c in zip(universe, ctxs or []):
            name = (u or {}).get("name")
            f = (c or {}).get("funding")
            if name is None or f is None:
                continue
            # Builder-dex universes already return fully-qualified names ('xyz:TSLA'); the main dex returns
            # bare ones ('BTC'). Only add the dex prefix when it isn't already there, so the key matches the
            # /prices feed exactly (never 'xyz:xyz:TSLA').
            key = name if (not dex or ":" in name) else f"{dex}:{name}"
            try:
                out[key] = float(f)
            except (TypeError, ValueError):
                pass
    return out


def get_funding() -> tuple[dict[str, float], float]:
    """(funding_by_symbol, updated_at_epoch). Cached for _TTL seconds; on a fetch miss returns the last good
    snapshot so a transient HL blip never blanks the display."""
    now = time.time()
    with _lock:
        if now - _cache["ts"] < _TTL and _cache["data"]:
            return _cache["data"], _cache["ts"]
    data = _fetch()
    with _lock:
        if data:
            _cache["data"] = data
            _cache["ts"] = now
        return _cache["data"], _cache["ts"]
