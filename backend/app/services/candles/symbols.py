"""symbols.py — canonical symbol -> per-source config for candle ingestion. THE normalization layer that
reconciles the venues' quirks so every source lands on ONE scale:

- Canonical prices are stored on HL's scale, so the live HL `allMids` feed plugs into the same chart with
  no rescale. For low-value "k" coins HL quotes per 1000 tokens (kPEPE) and Binance FUTURES uses the same
  1000x convention (1000PEPE) — so `scale` = 1.0 lines them up natively (Binance SPOT would be per-1 token,
  needing scale = 1000 — the seam this layer exists to hide).
- `source` picks the market: 'futures' = Binance perp (matches HL's perp, no basis seam). Per-symbol so a
  future stock/commodity coin can route to a different adapter (Databento/HL) without touching the rest.
- `binance` is the kline symbol; `hl` is the live-feed (allMids) symbol.

Crypto only here (Binance's domain). Stocks/indexes/commodities are a separate asset class (Databento / HL
stock-perps) — a future source module. Add a coin = add to the list, not a migration.
"""
from __future__ import annotations

# Standard coins: HL uses the bare ticker, Binance futures uses TICKER+USDT, scale 1.0.
_STD = [
    "BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "ADA", "LINK", "AVAX", "SUI", "AAVE", "LTC", "BCH", "DOT",
    "UNI", "NEAR", "XMR", "HYPE", "TAO", "TRX", "ATOM", "ARB", "OP", "INJ", "FIL", "MKR", "CRV", "LDO",
    "SEI", "WLD", "JUP", "TIA", "ENA", "ONDO", "POL", "VIRTUAL", "WLFI",
]

SYMBOLS: dict[str, dict] = {
    t: {"hl": t, "binance": f"{t}USDT", "source": "futures", "scale": 1.0} for t in _STD
}

# "k" coins: HL 'kPEPE'/'kSHIB' (per 1000 tokens) == Binance futures '1000PEPE'/'1000SHIB' (per 1000) ->
# scale 1.0 aligns them; canonical is therefore the per-1000 price, matching HL's live feed.
SYMBOLS["PEPE"] = {"hl": "kPEPE", "binance": "1000PEPEUSDT", "source": "futures", "scale": 1.0}
SYMBOLS["SHIB"] = {"hl": "kSHIB", "binance": "1000SHIBUSDT", "source": "futures", "scale": 1.0}

# ---- NON-crypto via Databento (source='databento' routes to databento.py for backfill) -------------------
# Backfill (deep HISTORY) = Databento; forward feed + live tip = an HL perp dex (real-time). `hl` is the
# dex-qualified HL symbol. The SAME dex must supply both the forward candles (candleSnapshot) AND the tip
# (allMids) so the tip matches the last bar — and it must actually HAVE candles. Most symbols use `xyz`;
# SPY/QQQ live only on `mkts` (US500 / USTECH=Nasdaq-100), which has solid candles there. (Note: `mkts:GOLD`
# has a mid but NO candles, so GOLD stays on `xyz` — ~2% below Databento's COMEX history = a one-time seam.)
# A None hl = not on HL → static history only, no forward/tip. See hl.py for the forward fetch.
_HL = {"SPY": "mkts:US500", "QQQ": "mkts:USTECH"}   # per-symbol dex overrides; everything else = xyz:<sym>

# Stocks + ETFs: Databento consolidated US equities (DBEQ.BASIC), native ticker. History starts 2023-03.
_EQ = [
    "AAPL", "AMZN", "AVGO", "BABA", "COIN", "CRCL", "GOOGL", "HOOD", "INTC", "META", "MSFT", "MSTR", "MU",
    "NVDA", "PLTR", "SNDK", "TSLA", "TSM", "SPY", "QQQ", "EWY", "EWJ",
]
for _t in _EQ:
    SYMBOLS[_t] = {"source": "databento", "hl": _HL.get(_t, f"xyz:{_t}"),
                   "dataset": "DBEQ.BASIC", "db_symbol": _t, "stype": "raw_symbol", "scale": 1.0}

# Commodities: CME/COMEX/NYMEX front-month CONTINUOUS futures (GLBX.MDP3, volume roll -> ".v.0"). canonical is
# the plain name; db_symbol is the continuous contract root. History to 2015. Forward feed = best-match HL dex.
_FUT = {"GOLD": "GC.v.0", "SILVER": "SI.v.0", "PLATINUM": "PL.v.0", "PALLADIUM": "PA.v.0",
        "CL": "CL.v.0", "COPPER": "HG.v.0"}
for _canon, _dbsym in _FUT.items():
    SYMBOLS[_canon] = {"source": "databento", "hl": _HL.get(_canon, f"xyz:{_canon}"), "dataset": "GLBX.MDP3",
                       "db_symbol": _dbsym, "stype": "continuous", "scale": 1.0}


# ---- display grouping for the Markets picker (crypto / stocks / etfs / commodities) ---------------------
# Coarse asset class per symbol so the UI can group the picker; derived from the existing config so adding a
# coin still needs no extra bookkeeping (a Binance-'futures' coin is crypto; Databento splits into the
# continuous-futures commodities, a small ETF set, and everything else = single-name stocks).
_ETFS = {"SPY", "QQQ", "EWY", "EWJ"}


def category(canonical: str) -> str:
    cfg = SYMBOLS.get(canonical, {})
    if cfg.get("source") == "futures":
        return "crypto"
    if canonical in _FUT:
        return "commodities"
    if canonical in _ETFS:
        return "etfs"
    return "stocks"
