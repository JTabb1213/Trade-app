"""activity.py — the READ side of the activity mirror: turn the locally-stored raw HL events (activity_store)
into the logged-in account's "Position" + "Trade history" views, at ZERO Hyperliquid cost. Mirrors aggregate.py
(the value side): reconcile happens in the collector; here we just read the local rows and reconstruct round
trips with the SAME pure pairing the live path uses (hl_activity.build_activity).

Two shapes:
  - account_coin_activity(account_id, canonical): every open position + closed trade for ONE coin, aggregated
    across the account's wallets — the asset chart page ("your SOL position" + "your SOL trades").
  - wallet_activity(account_id, address): ONE owned wallet's full activity — the Wallets-tab detail (replacing
    its old live /lookup/activity call). Ownership is validated against the account's wallet list.
"""
from __future__ import annotations

from app.services.hl import hl_activity
from app.services.identity import wallets as wallets_service
from app.services.portfolio import activity_store, mark, snapshots
from app.services.prices.store import make_store


def _account_addresses(account_id: int) -> list[str]:
    return sorted({w["address"] for w in wallets_service.list_wallets(account_id) if w.get("address")})


def ledger_perps(address: str, mids: dict[str, str] | None = None) -> dict[str, dict]:
    """{bare_coin: marked-perp-line} for one address's open perp positions, from the holdings ledger marked
    against live mids (mark.mark_holdings_detailed). Carries mark price, notional, uPnL, leverage, margin —
    the live side that fills (round trips) don't have. Used to enrich open positions with an all-in P&L."""
    rows = snapshots.get_holdings([address]).get(address) or []
    lines = mark.mark_holdings_detailed(rows, mids)
    return {l["asset"]: l for l in lines if l.get("kind") == "perp"}


def open_realized_by_coin(address: str) -> dict[str, dict]:
    """{bare_coin: open round-trip} for one address, from the local fills mirror — the realized side
    (entry/exit fee, funding, net_pnl) of each currently-open position."""
    fills = activity_store.read_fills(address)
    if not fills:
        return {}
    funding = activity_store.read_funding(address)
    built = hl_activity.build_activity(fills, funding, [], address)
    return {t["coin"]: t for t in built["open_positions"]}


def _enrich_open(trip: dict, perp: dict | None) -> None:
    """Attach the LIVE side to an open round-trip (in place): mark price, position value (notional),
    unrealized P&L, leverage, margin. `net_pnl` on the trip is REALIZED-only (fees+funding); the display's
    all-in number = net_pnl + unrealized_pnl (done client-side so the round-trip stays fills-derived)."""
    if not perp:
        return
    trip["mark_px"] = perp.get("price")
    trip["notional"] = perp.get("notional")
    trip["unrealized_pnl"] = perp.get("upnl")
    trip["leverage"] = perp.get("leverage")
    trip["margin_used"] = perp.get("margin_used")


def account_coin_activity(account_id: int, canonical: str) -> dict:
    """{coin, open_positions, round_trips} for one coin across every wallet the account owns. Each wallet's
    fills/funding are paired independently (a position is per-wallet), then the trips are merged newest-first.
    OPEN positions are enriched with the live ledger mark (uPnL / notional / leverage / margin) so the chart
    page can show an all-in P&L + position size. Reads the local mirror only — no HL call."""
    coin = canonical.strip()
    mids, _ = make_store().get_mids()
    open_positions: list[dict] = []
    round_trips: list[dict] = []
    for addr in _account_addresses(account_id):
        fills = activity_store.read_fills(addr, coin)
        if not fills:
            continue
        funding = activity_store.read_funding(addr, coin)
        built = hl_activity.build_activity(fills, funding, [], addr)
        perps = ledger_perps(addr, mids)
        for t in built["open_positions"]:
            _enrich_open(t, perps.get(t["coin"]))
        open_positions.extend(built["open_positions"])
        round_trips.extend(built["round_trips"])
    open_positions.sort(key=lambda t: t["open_time"], reverse=True)
    round_trips.sort(key=lambda t: (t["close_time"] or t["open_time"]), reverse=True)
    return {"coin": coin, "open_positions": open_positions, "round_trips": round_trips}


def wallet_activity(account_id: int, address: str) -> dict:
    """One owned wallet's full activity (round trips + open positions + transfers + totals) from the local
    mirror, with OPEN positions enriched by the live ledger mark (uPnL / notional / leverage / margin) so the
    Wallets tab shows the same all-in P&L as the chart page. Raises PermissionError if the address isn't one
    of this account's wallets."""
    addr = address.strip().lower()   # the mirror stores addresses lowercase; read with the same form
    owned = {a.lower() for a in _account_addresses(account_id)}
    if addr not in owned:
        raise PermissionError(f"address {address} is not one of this account's wallets")
    fills = activity_store.read_fills(addr)
    funding = activity_store.read_funding(addr)
    ledger = activity_store.read_ledger(addr)
    built = hl_activity.build_activity(fills, funding, ledger, addr)
    if built["open_positions"]:
        mids, _ = make_store().get_mids()
        perps = ledger_perps(addr, mids)
        for t in built["open_positions"]:
            _enrich_open(t, perps.get(t["coin"]))
    return built
