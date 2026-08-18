"""backfill.py — one-time historical seed of the OHLCV store. Dispatches per symbol on its `source`:
- CRYPTO (Binance): fetch each display interval Binance serves directly (5m/1h/1d/1w), derive 2w from 1w.
- NON-crypto (Databento): fetch the intervals Databento serves (1m/1h/1d), derive 5m from 1m + 1w from 1d,
  then 2w from 1w. Both share the derive/rollup so nothing seams. Run:
  `python -m app.services.candles.backfill` (optionally naming symbols: `... BTC AAPL GOLD`).
Per-symbol resilient: a symbol not on its source is logged and skipped, never aborting the run.
"""
from __future__ import annotations

import sys
import time

from app.services.candles import databento
from app.services.candles import hl as hl_source
from app.services.candles.binance import INTERVALS, fetch_klines
from app.services.candles.db import get_conn, upsert_candles
from app.services.candles.derive import derive
from app.services.candles.rollup import rollup_2w
from app.services.candles.symbols import SYMBOLS

_DAY = 86_400_000
# HL forward-seam: rebuild the most recent _HL_SEAM_CUTOVER from pure 24/7 HL (candleSnapshot caps ~17.5d, so
# 10d leaves headroom for a clean join); fetch a little extra so there's an HL bar at the cutover for the ratio.
_HL_SEAM_CUTOVER = 10 * _DAY
_HL_FETCH_DAYS = 15 * _DAY


def hl_forward_seam(conn, canonical: str, cfg: dict) -> str:
    """Make a freshly-backfilled Databento symbol match its live HL forward feed, so RE-backfilling never
    reopens a seam. Two seams, one operation at cutover T = now - _HL_SEAM_CUTOVER:
      (1) SCALE the deep Databento history (<T) by HL(T)/Databento(T) — fixes the commodity perp-vs-COMEX
          basis step; ratio ≈ 1.0 for stocks so it's a no-op there.
      (2) REBUILD >=T from pure HL 5m (24/7) + re-derive 1h/1d, then 1w from the full 1d — fixes the stock
          overnight GAPS (Databento equities are market-hours only; HL stock perps trade 24/7).
      (3) NORMALIZE deep volume onto HL's scale (weekday-median match) so the volume histogram doesn't jump
          ~10-40x at the seam (Databento market volume vs HL perp volume).
    Mirrors the forward collector (derives coarser bars from HL 5m). A symbol with no HL feed is left as
    Databento-only history (nothing we can do; market-hours gaps remain, acceptable at daily granularity)."""
    hl_sym = cfg.get("hl")
    if not hl_sym:
        return "no HL feed — left as Databento history"
    now = int(time.time() * 1000)
    hl_rows = hl_source.fetch_candles(hl_sym, "5m", now - _HL_FETCH_DAYS, now)
    if not hl_rows:
        return f"no HL data for {hl_sym} — left as Databento history"
    T = now - _HL_SEAM_CUTOVER
    # Basis to align the deep history to HL, measured AT THE CUTOVER (the join point) over a window straddling
    # T — NOT the recent-most window. The HL-vs-Databento basis is TIME-VARYING: a continuous-future roll steps
    # it (Databento's ".v.0" jumps to a new front month; the HL perp doesn't), so the recent basis can differ
    # from the basis where the deep history actually meets HL. What the deep must match is HL at T. Same-hour
    # 1h bars (both sources have them here; hourly avoids the daily-close timing skew and the 5m intraday
    # offset) → median. ≈1.0 when unrolled; the roll's step when a roll sits between T and now. Few → aligned.
    from statistics import median
    db_1h = {r[0]: r[4] for r in databento.fetch_ohlcv(cfg, "1h", T - 3 * _DAY, T + 2 * _DAY)}
    hl1h = {}
    for r in sorted(hl_rows):
        hl1h[r[0] - r[0] % 3_600_000] = r[4]   # last 5m close in the hour
    pairs = [hl1h[t] / db_1h[t] for t in db_1h if t in hl1h and db_1h[t] > 0]
    ratio = median(pairs) if len(pairs) >= 12 else 1.0
    with conn:
        if abs(ratio - 1.0) > 0.001:   # commodities: close the basis step; stocks (~1.0): skip
            for iv in ("5m", "1h", "1d", "1w"):
                conn.execute("UPDATE candle SET open=open*?, high=high*?, low=low*?, close=close*? "
                             "WHERE symbol=? AND interval=? AND open_time<?",
                             (ratio, ratio, ratio, ratio, canonical, iv, T))
        for iv in ("5m", "1h", "1d", "1w"):   # clear the recent window; rebuild it from pure HL below
            conn.execute("DELETE FROM candle WHERE symbol=? AND interval=? AND open_time>=?", (canonical, iv, T))
    recent = [r for r in hl_rows if r[0] >= T]
    upsert_candles(conn, canonical, "5m", recent)
    derive(conn, canonical, "1h", now, source="5m", since_ms=T)
    derive(conn, canonical, "1d", now, source="5m", since_ms=T)
    derive(conn, canonical, "1w", now, source="1d", since_ms=0)   # from full 1d: spans the scaled/HL boundary
    rollup_2w(conn, canonical)
    # Volume seam: Databento volume (whole equity/futures market) is a different SCALE than HL perp volume, so
    # the histogram would jump ~10-40x at T. Normalize the deep volume so its WEEKDAY median matches HL's — a
    # continuous histogram (the absolute numbers become relative-only, which is all volume bars convey here).
    # Weekday-median on both sides is robust to Databento's noisy daily volume and HL's thin weekend bars.
    import datetime as _dt

    def _wd_med(rows):
        vs = [v for ot, v in rows
              if v and v > 0 and _dt.datetime.fromtimestamp(ot / 1000, _dt.timezone.utc).weekday() < 5]
        return median(vs) if vs else 0.0

    hl_vmed = _wd_med(conn.execute("SELECT open_time, volume FROM candle WHERE symbol=? AND interval='1d' "
                                   "AND open_time>=?", (canonical, T)).fetchall())
    deep_vmed = _wd_med(conn.execute("SELECT open_time, volume FROM candle WHERE symbol=? AND interval='1d' "
                                     "AND open_time>=? AND open_time<?", (canonical, T - 150 * _DAY, T)).fetchall())
    vnote = ""
    if hl_vmed and deep_vmed:
        vfactor = hl_vmed / deep_vmed
        with conn:   # scales every interval's deep bars (1h/1d/1w/2w) uniformly — volume is additive
            conn.execute("UPDATE candle SET volume=volume*? WHERE symbol=? AND open_time<?",
                         (vfactor, canonical, T))
        vnote = f", vol×{vfactor:.3f}"
    return f"ratio={ratio:.4f}, rebuilt {len(recent)} HL 5m bars from {'%s' % hl_sym} at cutover{vnote}"


def backfill_binance(conn, canonical: str, cfg: dict) -> None:
    for interval in ("5m", "1h", "1d", "1w"):
        start = int(time.time() * 1000) - INTERVALS[interval][1]
        rows = fetch_klines(cfg, interval, start)
        upsert_candles(conn, canonical, interval, rows)
        print(f"  {canonical} {interval}: {len(rows)} candles")
    print(f"  {canonical} 2w: {rollup_2w(conn, canonical)} candles (derived from 1w)")


def backfill_databento_group(conn, canonicals: list[str]) -> None:
    """Backfill a GROUP of Databento symbols that share (dataset, stype) with BATCHED requests — one request
    per interval for the whole group, not per symbol. Decisive for GLBX continuous futures (~1-2 min/request):
    6 commodities go from 18 requests to 3. 1m only seeds 5m for the 1D view (short window); 1h feeds 1W; 1d
    feeds 1M/6M/1Y and derives 1w/2w."""
    import pandas as pd
    now = int(time.time() * 1000)
    cfg0 = SYMBOLS[canonicals[0]]
    dataset, stype = cfg0["dataset"], cfg0["stype"]
    by_dbsym = {SYMBOLS[c]["db_symbol"]: c for c in canonicals}   # db_symbol -> canonical
    dbsyms = list(by_dbsym)
    d1_start = int(pd.Timestamp(databento.HISTORY_START.get(dataset, "2020-01-01"), tz="UTC").value // 1_000_000)

    def _store(interval: str, batch: dict) -> None:
        for dbsym, rows in batch.items():
            canon = by_dbsym.get(dbsym)
            if canon:
                upsert_candles(conn, canon, interval, rows)
        print(f"  [{dataset} {interval}] {sum(len(r) for r in batch.values())} rows / {len(batch)} symbols")

    # 1m (seeds 5m — 1 day view, short window) + 1h (feeds the 1W view — ~7 days needed): one batch each.
    _store("1m", databento.fetch_ohlcv_multi(dataset, stype, dbsyms, "1m", now - 5 * _DAY, now))
    _store("1h", databento.fetch_ohlcv_multi(dataset, stype, dbsyms, "1h", now - 40 * _DAY, now))
    # 1d deep history: CHUNK by time. A single many-year x N-symbol continuous request 504s the gateway, so
    # fetch in ~3-year windows (still batched across symbols) and stitch — each request stays well under the
    # server timeout. Feeds 1M/6M/1Y directly and derives 1w/2w (MAX).
    chunk = 3 * 365 * _DAY
    cur = d1_start
    while cur < now:
        end = min(cur + chunk, now)
        _store("1d", databento.fetch_ohlcv_multi(dataset, stype, dbsyms, "1d", cur, end))
        cur = end
    for canon in canonicals:
        derive(conn, canon, "5m", now, source="1m", since_ms=0)
        derive(conn, canon, "1w", now, source="1d", since_ms=0)
        rollup_2w(conn, canon)
    print(f"  derived+rolled: {canonicals}")
    # Replace the recent window with the live 24/7 HL feed so this backfill leaves no seam (stock overnight
    # gaps / commodity basis step) — the same repair the forward collector maintains going forward.
    for canon in canonicals:
        print(f"  [HL seam] {canon}: {hl_forward_seam(conn, canon, SYMBOLS[canon])}")


def main() -> None:
    from collections import defaultdict

    wanted = [a.upper() for a in sys.argv[1:]] or list(SYMBOLS)
    wanted = [c for c in wanted if c in SYMBOLS] or wanted
    conn = get_conn()
    ok, failed = [], []
    # Crypto is per-symbol (Binance klines are one symbol/request); Databento is batched by (dataset, stype).
    crypto = [c for c in wanted if SYMBOLS.get(c, {}).get("source") != "databento"]
    dbento = [c for c in wanted if SYMBOLS.get(c, {}).get("source") == "databento"]
    try:
        for canonical in crypto:
            try:   # per-symbol: a symbol not on Binance is logged, not fatal
                backfill_binance(conn, canonical, SYMBOLS[canonical])
                ok.append(canonical)
            except Exception as e:   # noqa: BLE001
                print(f"  FAILED {canonical} ({SYMBOLS[canonical]['binance']}): {e}")
                failed.append(canonical)
        groups: dict[tuple, list[str]] = defaultdict(list)
        for c in dbento:
            cfg = SYMBOLS[c]
            groups[(cfg["dataset"], cfg["stype"])].append(c)
        for canonicals in groups.values():
            try:   # per-group: a bad group is logged, not fatal
                backfill_databento_group(conn, canonicals)
                ok.extend(canonicals)
            except Exception as e:   # noqa: BLE001
                print(f"  FAILED databento group {canonicals}: {e}")
                failed.extend(canonicals)
    finally:
        conn.close()
    print(f"backfill done: {len(ok)} ok, {len(failed)} failed" + (f" -> {failed}" if failed else ""))


if __name__ == "__main__":
    main()
