"""canonical.py — the venue-blind identity + price-key layer for the holdings engine. Two tiny jobs, both
so the ledger stores one normalized shape while the mark loop still finds each asset under the exact key the
live feed uses.

  to_canonical(network, raw) -> the `asset` symbol stored in the ledger. For HL that's the coin with its dex
      prefix stripped ('xyz:AAPL' -> 'AAPL', 'BTC' -> 'BTC'). The leading-k low-value convention ('kPEPE')
      is deliberately KEPT: HL quotes a k-coin's quantity AND entry_price AND live mid all in that same
      per-1000 domain, so `quantity × price` stays a correct USD notional. Un-k-ing here would desync them.

  price_key(asset, network) -> the key to look that asset up under in the price feed. HL `allMids` is stored
      BARE on the main/crypto dex ('BTC','kPEPE') and DEX-QUALIFIED on the stock/commodity dexes
      ('xyz:AAPL','mkts:US500') — exactly how services/prices/collector.py writes them — so we rebuild that
      from the row's (asset, network). One convention, reused; no second source of truth.

Adding a venue later means its provider emits (asset, network) in this same vocabulary, or extends these two
functions — the mark engine, ledger, and API never learn a venue's name.
"""
from __future__ import annotations

# HL perp dexes whose allMids keys are dex-qualified (main/crypto + spot are bare).
_QUALIFIED_DEXES = ("xyz", "mkts")


def to_canonical(network: str, raw: str) -> str:
    """Strip any dex prefix from a venue's raw coin id to get the stored asset symbol. Prefix-strip only —
    the k-notation is preserved on purpose (see module docstring)."""
    return raw.split(":", 1)[-1] if ":" in raw else raw


def price_key(asset: str, network: str) -> str:
    """Rebuild the live-feed lookup key for a stored (asset, network). Dex-qualified for the stock/commodity
    perp dexes, bare everywhere else — matching the price collector's key namespace exactly."""
    if network in _QUALIFIED_DEXES:
        return f"{network}:{asset}"
    return asset
