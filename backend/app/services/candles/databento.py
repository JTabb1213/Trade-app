"""databento.py — Databento source for the NON-crypto asset classes (stocks/ETFs/indexes via consolidated US
equities; commodities via CME/COMEX/NYMEX futures). Binance is crypto; this is everything else. Equities use
DBEQ.BASIC + raw_symbol; commodities use GLBX.MDP3 front-month CONTINUOUS futures (volume roll — the rollover
stitching happens server-side). Databento offers ohlcv-1m/1h/1d natively (no 5m/1w), so the backfill fetches
1m/1h/1d and DERIVES 5m from 1m + 1w from 1d (same derive/rollup as crypto). Prices come back in dollars;
`ts_event` is the bar's OPEN time (UTC). Key in DATABENTO_API_KEY; cost is metered (get_cost before pulls).
"""
from __future__ import annotations

# ohlcv schema per stored interval that Databento serves DIRECTLY (5m/1w are derived, not fetched here).
_SCHEMA = {"1m": "ohlcv-1m", "1h": "ohlcv-1h", "1d": "ohlcv-1d"}

# How far back to fetch 1d history per dataset (equities data only starts 2023-03; futures go to 2010 but we
# cap for size/cost). 5m/1w derive from these; 1m/1h are bounded-recent windows the caller passes.
HISTORY_START = {"DBEQ.BASIC": "2023-03-28", "GLBX.MDP3": "2015-01-01"}

# Databento historical isn't real-time — each dataset/schema has a lagging available END (e.g. equities-Basic
# only through yesterday). Clamp queries to it (a query past the end 422s). Cached per (dataset, schema).
_end_cache: dict[tuple[str, str], int] = {}


def _available_end_ms(client, dataset: str, schema: str) -> int:
    key = (dataset, schema)
    if key not in _end_cache:
        import pandas as pd
        rng = client.metadata.get_dataset_range(dataset=dataset)
        sch = rng.get("schema", {}).get(schema)
        _end_cache[key] = int(pd.Timestamp((sch or rng)["end"]).value // 1_000_000)
    return _end_cache[key]


def fetch_ohlcv(cfg: dict, interval: str, start_ms: int, end_ms: int | None = None) -> list[tuple]:
    """Return normalized (open_time_ms, o, h, l, c, v) rows for one symbol/interval from Databento. Rows whose
    symbol didn't map (Databento leaves them None) are dropped by requesting exactly this one symbol."""
    import time as _t

    import databento as db
    import pandas as pd

    schema = _SCHEMA[interval]
    client = db.Historical()   # reads DATABENTO_API_KEY
    end_ms = min(end_ms or int(_t.time() * 1000), _available_end_ms(client, cfg["dataset"], schema))
    if end_ms <= start_ms:
        return []
    start = pd.Timestamp(start_ms, unit="ms", tz="UTC").isoformat()
    end = pd.Timestamp(end_ms, unit="ms", tz="UTC").isoformat()
    store = client.timeseries.get_range(
        dataset=cfg["dataset"], symbols=[cfg["db_symbol"]], schema=schema,
        start=start, end=end, stype_in=cfg["stype"],
    )
    df = store.to_df().reset_index()   # ts_event is the index by default
    if df.empty:
        return []
    scale = cfg["scale"]
    rows: list[tuple] = []
    for r in df.itertuples(index=False):
        rows.append((
            int(pd.Timestamp(r.ts_event).value // 1_000_000),
            float(r.open) * scale, float(r.high) * scale, float(r.low) * scale,
            float(r.close) * scale, float(r.volume),
        ))
    return rows


def fetch_ohlcv_multi(dataset: str, stype: str, db_symbols: list[str], interval: str,
                      start_ms: int, end_ms: int | None = None) -> dict[str, list[tuple]]:
    """ONE request for MANY symbols (Databento accepts a symbol list) -> {db_symbol: [rows]}. Far fewer
    requests than one-per-symbol — decisive for the slow GLBX continuous-contract requests (~1-2 min each).
    Prices are dollars (scale is 1.0 for all Databento symbols today; apply per-symbol if that ever changes)."""
    import time as _t

    import databento as db
    import pandas as pd

    schema = _SCHEMA[interval]
    client = db.Historical()
    end_ms = min(end_ms or int(_t.time() * 1000), _available_end_ms(client, dataset, schema))
    if end_ms <= start_ms:
        return {}
    start = pd.Timestamp(start_ms, unit="ms", tz="UTC").isoformat()
    end = pd.Timestamp(end_ms, unit="ms", tz="UTC").isoformat()
    store = client.timeseries.get_range(dataset=dataset, symbols=list(db_symbols), schema=schema,
                                        start=start, end=end, stype_in=stype)
    df = store.to_df().reset_index()
    out: dict[str, list[tuple]] = {}
    if df.empty:
        return out
    for r in df.itertuples(index=False):
        sym = r.symbol
        if not sym:   # Databento leaves unmapped rows None
            continue
        out.setdefault(sym, []).append((
            int(pd.Timestamp(r.ts_event).value // 1_000_000),
            float(r.open), float(r.high), float(r.low), float(r.close), float(r.volume),
        ))
    return out
