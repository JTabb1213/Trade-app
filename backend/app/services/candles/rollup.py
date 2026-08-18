"""rollup.py — derive a coarser interval from a finer one (open=first, close=last, high=max, low=min,
volume=sum). Today just 2w from 1w (Binance offers no 2w interval); the same helper generalizes to
5m->1h->1d->1w if we ever stop fetching those directly. Shared by the backfill and the forward collector.
"""
from __future__ import annotations

from app.services.candles.db import read_candles, upsert_candles

_WEEK_MS = 604_800_000


def rollup_2w(conn, symbol: str) -> int:
    """(Re)derive all 2w candles for `symbol` from its stored 1w candles. Buckets each 1w by its 2-week
    window so pairing is stable across runs. Idempotent (upsert)."""
    weeks = read_candles(conn, symbol, "1w", limit=100_000)
    if not weeks:
        return 0
    groups: dict[int, list] = {}
    for c in weeks:
        groups.setdefault(c["open_time"] // (2 * _WEEK_MS), []).append(c)
    rows = []
    for key in sorted(groups):
        g = sorted(groups[key], key=lambda c: c["open_time"])
        rows.append((g[0]["open_time"], g[0]["open"], max(c["high"] for c in g),
                     min(c["low"] for c in g), g[-1]["close"], sum(c["volume"] for c in g)))
    upsert_candles(conn, symbol, "2w", rows)
    return len(rows)
