"""derive.py — build coarser candles from the stored 5m base, each at its REAL boundary: 1h = clock hour,
1d = UTC midnight, 1w = Monday 00:00 UTC (matching Binance/HL). This is what lets the forward collector fetch
ONLY 5m and derive the rest — every coarser bar is an exact aggregation of one source series
(open=first, close=last, high=max, low=min, volume=sum), equal to the exchange's own coarser candle to the
cent (verified against the Binance-native backfill). Recomputes a bounded recent TAIL each cycle: cheap,
idempotent, and robust to a missed cycle landing on a boundary rollover (the tail re-completes it).
"""
from __future__ import annotations

from app.services.candles.db import read_candles, upsert_candles

_MIN5 = 300_000
_HOUR = 3_600_000
_DAY = 86_400_000
_WEEK = 604_800_000
# How far back to recompute each interval from its source every cycle (forward collector) — well inside the
# source window, so every recomputed bar is FULLY covered (no partial-edge bars). Used only when the caller
# doesn't pass since_ms.
_TAIL = {"5m": 2 * _DAY, "1h": 2 * _DAY, "1d": 8 * _DAY, "1w": 4 * _WEEK}


def _bucket_start(t: int, interval: str) -> int:
    """The open_time of the coarser bar that a finer candle opening at `t` (epoch ms) belongs to."""
    if interval == "5m":
        return t - t % _MIN5
    if interval == "1h":
        return t - t % _HOUR
    if interval == "1d":
        return t - t % _DAY
    if interval == "1w":
        day_index = t // _DAY
        weekday = (day_index + 3) % 7   # 1970-01-01 was a Thursday, so Monday = 0
        return (day_index - weekday) * _DAY
    raise ValueError(f"cannot derive interval {interval!r}")


def derive(conn, symbol: str, target: str, now_ms: int, source: str = "5m",
           since_ms: int | None = None) -> int:
    """Aggregate `source` candles into `target` bars and upsert them. Crypto derives 1h/1d/1w from 5m (recent
    tail); Databento derives 5m from 1m and 1w from 1d (full, since_ms=0). Idempotent."""
    since = since_ms if since_ms is not None else now_ms - _TAIL[target]
    src = read_candles(conn, symbol, source, start_ms=since, limit=1_000_000)
    if not src:
        return 0
    groups: dict[int, list] = {}
    for c in src:
        groups.setdefault(_bucket_start(c["open_time"], target), []).append(c)
    rows = []
    for start in sorted(groups):
        g = sorted(groups[start], key=lambda c: c["open_time"])
        rows.append((start, g[0]["open"], max(c["high"] for c in g),
                     min(c["low"] for c in g), g[-1]["close"], sum(c["volume"] for c in g)))
    upsert_candles(conn, symbol, target, rows)
    return len(rows)
