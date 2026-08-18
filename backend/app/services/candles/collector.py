"""collector.py — the forward, self-updating candle collector: keeps the store current so charts never go
stale. Every CANDLE_POLL_SECS it fetches ONLY the 5m candles that have appeared since each symbol's newest
stored 5m bar, upserts them (INSERT OR REPLACE also COMPLETES the previously-forming bar as it closes), then
DERIVES 1h/1d/1w/2w from that 5m (derive.py + rollup.py) — every coarser bar is an exact aggregation of 5m,
so 5m is all we fetch. Anchoring on the newest stored bar makes it self-healing: any downtime auto-fills on
the next successful cycle (gaps handled), bounded by each source's page size.

Forward SOURCE is per symbol: CRYPTO -> Binance klines (matches the Binance backfill, no seam); STOCKS &
COMMODITIES -> HL candleSnapshot on their perp dex (hl.py), because Databento (their history source) is
history-only and lags, so HL is what makes them "grow like crypto" in real time. One process serves every
user. The allMids feeds (aa-price-collector) are separate — those animate the live tip; this fills the bars.
Runs as systemd aa-candle-collector. Run: `python -m app.services.candles.collector`.
"""
from __future__ import annotations

import logging
import os
import time

from app.core import error_log
from app.services.candles import hl as hl_source
from app.services.candles.binance import INTERVALS, fetch_klines
from app.services.candles.db import get_conn, upsert_candles
from app.services.candles.derive import _TAIL, _bucket_start, derive
from app.services.candles.rollup import rollup_2w
from app.services.candles.symbols import SYMBOLS

_POLL_SECS = int(os.environ.get("CANDLE_POLL_SECS", "60"))
_HL_COLD_5M = 15 * 86_400_000   # cold-start 5m window for HL (candleSnapshot caps at 5000 bars ≈ 17d)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("candle_collector")


def _latest_open(conn, symbol: str, interval: str) -> int | None:
    row = conn.execute("SELECT MAX(open_time) FROM candle WHERE symbol=? AND interval=?",
                       (symbol, interval)).fetchone()
    return row[0]


def update_once(conn) -> int:
    """One pass over every symbol: fetch 5m since the last stored 5m bar (re-fetching that bar completes it if
    mid-formation), upsert, then derive 1h/1d/1w from 5m and 2w from 1w. Returns 5m rows fetched."""
    total = 0
    now = int(time.time() * 1000)
    for canonical, cfg in SYMBOLS.items():
        try:   # per-symbol: one failing must not stall the others
            last = _latest_open(conn, canonical, "5m")
            # Forward 5m source: crypto -> Binance klines; stocks/commodities -> HL candleSnapshot (real-time,
            # its own perp dex). Databento is history-only (its API lags), so HL is what makes them "grow".
            if cfg["source"] == "databento":
                hl_sym = cfg.get("hl")
                if not hl_sym:
                    continue   # not on HL -> static history only
                start = last if last is not None else now - _HL_COLD_5M
                rows = hl_source.fetch_candles(hl_sym, "5m", start, now)
            else:
                start = last if last is not None else now - INTERVALS["5m"][1]
                rows = fetch_klines(cfg, "5m", start)
            if rows:
                upsert_candles(conn, canonical, "5m", rows)
                total += len(rows)
            # Re-derive at least the normal per-interval tail, but reach back to the OLDEST 5m bar just
            # fetched. A recovery fetch after downtime returns the whole missed span in one page, so this
            # propagates a gap-fill up to the coarser bars even when it's older than a target's _TAIL —
            # without it, healed 5m older than the 1h tail (2d) never re-derives (the stale-1h-only bug).
            oldest = min((r[0] for r in rows), default=None)
            for interval in ("1h", "1d"):
                floor = now - _TAIL[interval]
                since = min(oldest, floor) if oldest is not None else floor
                derive(conn, canonical, interval, now, since_ms=since)
            # 1w from 1d, NOT 5m: stocks/commodities have HL 5m only in the recent window, so deriving 1w from
            # 5m corrupts weeks that predate it (partial sums overwrite the correct value each cycle). 1d is
            # complete for crypto (5m-derived) and databento (HL recent + Databento deep) alike. Align the tail
            # to a Monday so the boundary week is whole, not partial.
            derive(conn, canonical, "1w", now, source="1d", since_ms=_bucket_start(now - _TAIL["1w"], "1w"))
            rollup_2w(conn, canonical)
        except Exception as e:   # noqa: BLE001
            # lower urgency than the live price feed by design -- this backfills HISTORICAL chart depth,
            # not the live "what can I trade at" price, so a symbol falling behind degrades chart quality,
            # not live valuation.
            error_log.record(e, service="candle-collector", event="candle_update", detail={"symbol": canonical})
            log.warning("update %s failed: %s", canonical, e)
    return total


def main() -> None:
    log.info("candle collector starting, poll=%ss, symbols=%s", _POLL_SECS, list(SYMBOLS))
    while True:
        try:
            conn = get_conn()
            try:
                n = update_once(conn)
            finally:
                conn.close()
            log.info("update cycle: upserted %d candle-rows", n)
        except Exception as e:   # noqa: BLE001 — a collector must never die; log and keep polling
            # a WHOLE-CYCLE failure (e.g. can't even open the db) is worse than one symbol falling behind
            # above -- every symbol is stalled, not just one -- so this stays at the default "error" severity.
            error_log.record(e, service="candle-collector", event="candle_cycle")
            log.warning("update cycle failed: %s", e)
        time.sleep(_POLL_SECS)


if __name__ == "__main__":
    main()
