"""mark.py — the FAST loop: price the holdings ledger against the live feed, with ZERO exchange calls. Pure
arithmetic over local data (the ledger rows + the mids snapshot the aa-price-collector already maintains), so
the displayed value ticks as fast as it's read without adding any load on Hyperliquid.

    value(wallet) =
          Σ cash.quantity                                -- USDC / stables, price ≡ 1
        + Σ spot.quantity × price[asset]                 -- coins / shares held outright
        + Σ perp.quantity × (price[asset] − perp.entry)  -- unrealized PnL, marked live

Prices come from a CHAIN of PriceSources (first non-None wins): live HL mids → stablecoin peg → last candle
close. An asset no source can price is surfaced as `unpriced` — never silently counted as $0, so a missing
feed is visible rather than a fake dip. The result also carries the "book" split (spot / perp / onchain) the
snapshot curve already stores, so the reconcile loop keeps feeding the exact same history schema.
"""
from __future__ import annotations

from typing import Protocol

from app.services.portfolio import canonical
from app.services.prices.store import make_store

_STABLES = {"USDC", "USDT", "USD", "DAI", "USDE"}


class PriceSource(Protocol):
    def price(self, key: str) -> float | None: ...


class HLMids:
    """The live HL mids snapshot (services/prices). `key` is already the dex-qualified feed key
    (canonical.price_key), so this is a direct dict lookup — exactly the keys the collector stores."""

    def __init__(self, mids: dict[str, str]):
        self._mids = mids or {}

    def price(self, key: str) -> float | None:
        v = self._mids.get(key)
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None


class Stablecoin:
    """Peg USD-stables to 1.00 (matches by the bare symbol, dex prefix and all ignored)."""

    def price(self, key: str) -> float | None:
        return 1.0 if key.split(":", 1)[-1].upper() in _STABLES else None


class CandleClose:
    """Best-effort fallback: the most recent candle close from the local candle store. Only reached when the
    live feed hasn't got the asset. Never raises — a broken fallback just declines (returns None)."""

    def price(self, key: str) -> float | None:
        sym = key.split(":", 1)[-1]
        try:
            from app.services.candles import db as candles_db
            conn = candles_db.get_conn()
            try:
                for interval in ("5m", "1h", "1d"):
                    rows = candles_db.read_candles(conn, sym, interval, limit=1)
                    if rows:
                        return float(rows[-1]["close"])
            finally:
                conn.close()
        except Exception:   # noqa: BLE001 — a fallback price source must never break the mark
            return None
        return None


def _chain_price(sources: list[PriceSource], key: str) -> float | None:
    for s in sources:
        px = s.price(key)
        if px is not None:
            return px
    return None


def _sources(mids: dict[str, str] | None) -> list[PriceSource]:
    if mids is None:
        mids, _ = make_store().get_mids()
    return [HLMids(mids), Stablecoin(), CandleClose()]


def mark_holdings(holdings: list[dict], mids: dict[str, str] | None = None) -> dict:
    """Mark a single address's ledger rows (dicts with venue/network/kind/asset/quantity/entry_price) to
    live value. Pass a shared `mids` dict to price many wallets off one feed read. Returns:
        {value, breakdown:{cash,spot,perp}, books:{spot_usdc,perp_value,onchain_usdc}, unpriced:[...]}
    where value == cash + spot + perp == spot_usdc + perp_value + onchain_usdc (the snapshot invariant).
    breakdown groups by MONEY TYPE (cash = free USDC across HL-spot + on-chain; perp = the whole perp book,
    collateral + uPnL); books groups by the existing snapshot columns for history continuity."""
    sources = _sources(mids)
    spot_cash = spot_tok = perp_book = onchain = 0.0
    unpriced: list[dict] = []

    for h in holdings:
        venue = h["venue"]
        net = h["network"]
        kind = h["kind"]
        qty = float(h["quantity"])
        if kind == "cash":
            # USDC in one of three places: on-chain, the HL spot book, or a perp collateral anchor.
            if venue == "arbitrum":
                onchain += qty
            elif net == "spot":
                spot_cash += qty
            else:
                perp_book += qty
            continue

        px = _chain_price(sources, canonical.price_key(h["asset"], net))
        if px is None:
            unpriced.append({"asset": h["asset"], "network": net, "kind": kind})
            continue
        if kind == "spot":
            spot_tok += qty * px
        elif kind == "perp":
            perp_book += qty * (px - float(h["entry_price"] or 0.0))

    spot_book = spot_cash + spot_tok
    value = spot_book + perp_book + onchain
    return {
        "value": round(value, 6),
        "breakdown": {
            "cash": round(spot_cash + onchain, 6),
            "spot": round(spot_tok, 6),
            "perp": round(perp_book, 6),
        },
        "books": {
            "spot_usdc": round(spot_book, 6),
            "perp_value": round(perp_book, 6),
            "onchain_usdc": round(onchain, 6),
        },
        "unpriced": unpriced,
    }


def mark_holdings_detailed(holdings: list[dict], mids: dict[str, str] | None = None) -> list[dict]:
    """Per-ASSET line items for the domain drill-down (Cash / Coins / Perps), each carrying the `value` it
    contributes to its domain total — so summing a domain's lines equals mark_holdings()'s breakdown for that
    domain. Same price chain as mark_holdings (live mids → stable peg → last candle close).

    `domain` groups by money type: 'cash' (free USDC on HL-spot + on-chain), 'coins' (spot tokens held
    outright), 'perps' (perp positions valued at UNREALIZED PnL + the perp collateral as its own line). A perp
    line also carries size/entry/mark/notional/upnl/direction (the "Position" row). An asset no source can
    price is emitted with priced=False and value=None rather than silently dropped."""
    sources = _sources(mids)
    out: list[dict] = []
    for h in holdings:
        venue = h["venue"]
        net = h["network"]
        kind = h["kind"]
        qty = float(h["quantity"])
        asset = h["asset"]

        if kind == "cash":
            if venue == "arbitrum":
                domain, location = "cash", "Arbitrum"
            elif net == "spot":
                domain, location = "cash", "HL spot"
            else:
                domain, location = "perps", f"{net} collateral"   # perp margin, counts under Perps
            out.append({"domain": domain, "kind": "cash", "asset": "USDC", "location": location,
                        "network": net, "quantity": round(qty, 6), "price": 1.0,
                        "value": round(qty, 6), "priced": True})
            continue

        px = _chain_price(sources, canonical.price_key(asset, net))
        if px is None:
            dom = "coins" if kind == "spot" else "perps"
            out.append({"domain": dom, "kind": kind, "asset": asset, "network": net,
                        "quantity": round(qty, 6), "price": None, "value": None, "priced": False})
            continue

        if kind == "spot":
            out.append({"domain": "coins", "kind": "spot", "asset": asset, "network": net,
                        "quantity": round(qty, 8), "price": px, "value": round(qty * px, 6),
                        "priced": True})
        elif kind == "perp":
            entry = float(h["entry_price"] or 0.0)
            upnl = qty * (px - entry)
            out.append({"domain": "perps", "kind": "perp", "asset": asset, "network": net,
                        "direction": "long" if qty >= 0 else "short",
                        "quantity": round(qty, 8), "entry_price": entry, "price": px,
                        "notional": round(abs(qty) * px, 6), "upnl": round(upnl, 6),
                        "value": round(upnl, 6), "priced": True,
                        "leverage": h.get("leverage"),
                        "margin_used": (None if h.get("margin_used") is None
                                        else round(float(h["margin_used"]), 6))})
    return out
