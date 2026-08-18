"""hl_trade.py — place/close market orders on Hyperliquid using a wallet's stored AGENT key (trade-only,
cannot withdraw -- proven in db/verify_hl_transfer_mechanics.py, design in db/PASTE_KEY_FLOW.md).

Self-contained: builds its own Exchange + `requests` calls rather than importing the executor's broker
(bots/*/executor/brokers/providers/hl.py) -- that code is bot-process-specific (its own price-provider
plumbing, journals, etc). This ports just the sizing/fill-parsing logic that actually matters, verified
against the real HL SDK (see the `market_open`/`market_close`/`_slippage_price` source: sizing must be
rounded to the asset's szDecimals or HL rejects the order; market_close's own `sz=None` default already
reads the live position and closes it in full, so no local size tracking is needed here).

DEX: "" = HL's main dex (crypto: BTC, ETH, SOL, ...), "xyz" = the stock-perp builder dex (NVDA, TSLA,
...). The wire symbol HL expects is the plain coin on main ("BTC") or "xyz:COIN" on the builder dex.
"""
from __future__ import annotations

import eth_account
import requests
from hyperliquid.exchange import Exchange

from app.core import error_log
from app.core.config import HL_API

_TIMEOUT = 10
MIN_NOTIONAL_USD = 10.0   # HL's own order-size floor; also settings.py's floor for a custom cap
# Fallback APP-SIDE safety cap on this manual-trade path, used only if a caller doesn't pass its own
# `max_notional_usd` (below). routes/trade.py passes the account's own customizable cap instead --
# see services/identity/settings.py -- so this default only matters for other/future callers.
MAX_ORDER_NOTIONAL_USD = 50.0

_sz_cache: dict[str, dict[str, int]] = {}   # dex -> {wire_symbol: szDecimals}, cached for process life


class TradeError(Exception):
    """A user-fixable order problem: unknown symbol, below HL's minimum, over the app's safety cap, or
    Hyperliquid itself rejected the order (bad leverage, IOC missed at the given slippage, etc)."""


def _wire_symbol(dex: str, coin: str) -> str:
    coin = coin.strip().upper()
    return f"{dex}:{coin}" if dex else coin


def _post_info(body: dict) -> dict:
    try:
        r = requests.post(f"{HL_API}/info", json=body, timeout=_TIMEOUT)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.RequestException as e:
        error_log.record(e, event="hl_info", category="network", detail={"body_type": body.get("type")})
        raise TradeError(f"could not reach Hyperliquid: {e}") from e
    except ValueError as e:
        error_log.record(e, event="hl_info", category="data", detail={"body_type": body.get("type")})
        raise TradeError(f"malformed response from Hyperliquid: {e}") from e


def _sz_decimals(dex: str, wire_symbol: str) -> int:
    """HL REJECTS any order whose size has more decimal places than the asset's szDecimals -- fetched
    from `meta` once per dex and cached for this process's life (the universe is static within a run,
    same choice the executor's own HLClient makes)."""
    if dex not in _sz_cache:
        body: dict = {"type": "meta"}
        if dex:
            body["dex"] = dex
        universe = _post_info(body).get("universe", [])
        _sz_cache[dex] = {a["name"]: a["szDecimals"] for a in universe}
    decimals = _sz_cache[dex].get(wire_symbol)
    if decimals is None:
        raise TradeError(f"{wire_symbol} not found on Hyperliquid's {dex or 'main'} dex")
    return decimals


def _mid(dex: str, wire_symbol: str) -> float:
    body: dict = {"type": "allMids"}
    if dex:
        body["dex"] = dex
    v = _post_info(body).get(wire_symbol)
    if v is None:
        raise TradeError(f"no live price for {wire_symbol}")
    return float(v)


def _order_qty(dex: str, wire_symbol: str, notional_usd: float, px: float) -> float:
    decimals = _sz_decimals(dex, wire_symbol)
    qty = round(notional_usd / px, decimals)
    if qty * px < MIN_NOTIONAL_USD:
        raise TradeError(f"${qty * px:.2f} notional is below Hyperliquid's "
                         f"${MIN_NOTIONAL_USD:.0f} minimum for {wire_symbol}")
    return qty


def _order_ok(resp) -> bool:
    """True iff HL confirms at least one filled lot -- HL can return status="ok" for an order that
    still didn't fill (e.g. an IOC missed at the given slippage), so "ok" alone isn't enough. Mirrors
    the executor broker's own check (bots/*/executor/brokers/providers/hl.py::_order_ok)."""
    try:
        if not isinstance(resp, dict) or resp.get("status") != "ok":
            return False
        return any("filled" in s for s in resp["response"]["data"]["statuses"])
    except Exception:
        return False


def _fill_from_resp(resp, fallback_qty: float, fallback_px: float) -> tuple[float, float]:
    """Pull the REAL filled qty/avgPx out of HL's response, falling back to the pre-trade estimate
    only if the response shape surprises us (the trade itself already succeeded -- _order_ok confirmed
    that before this is ever called). Mirrors the executor broker's own _fill_from_resp."""
    try:
        for s in resp["response"]["data"]["statuses"]:
            f = s.get("filled")
            if f:
                return float(f["totalSz"]), float(f["avgPx"])
    except Exception:
        pass
    return fallback_qty, fallback_px


def _build_exchange(agent_key: str, account_address: str, dex: str) -> Exchange:
    """account_address = the account the agent trades FOR (agent signs, account holds funds/positions)
    -- the same 'agent signs, main owns' construction the executor uses. perp_dexs is ONLY builder-dex
    metadata (e.g. "xyz"); omit it entirely for the main dex (passing perp_dexs=[None] breaks the SDK's
    Info.__init__)."""
    wallet = eth_account.Account.from_key(agent_key)
    kwargs = {"perp_dexs": [dex]} if dex else {}
    return Exchange(wallet, base_url=HL_API, account_address=account_address, **kwargs)


def place_market_order(address: str, agent_key: str, dex: str, coin: str, side: str,
                       notional_usd: float, leverage: int = 2, isolated: bool = True,
                       slippage: float = 0.02, max_notional_usd: float = MAX_ORDER_NOTIONAL_USD) -> dict:
    """Open/increase a position with a market (IOC-limit) order sized in USD notional. `side` is 'buy'
    or 'sell'. `max_notional_usd`: the caller's own safety cap (routes/trade.py passes the account's
    customizable one from services/identity/settings.py); defaults to MAX_ORDER_NOTIONAL_USD only if the
    caller doesn't have one. Raises TradeError for anything user-fixable."""
    if side not in ("buy", "sell"):
        raise TradeError("side must be 'buy' or 'sell'")
    if notional_usd > max_notional_usd:
        raise TradeError(f"${notional_usd:.2f} exceeds this app's "
                         f"${max_notional_usd:.0f} per-order safety cap")
    wire_sym = _wire_symbol(dex, coin)
    ex = _build_exchange(agent_key, address, dex)

    # set leverage/margin-mode fresh before every entry -- HL remembers whatever was last set for this
    # symbol on this account (a prior manual trade, a different bot); never assume it's still what's
    # wanted (mirrors the executor broker's own reasoning).
    lev_resp = ex.update_leverage(int(leverage), wire_sym, not isolated)
    if not isinstance(lev_resp, dict) or lev_resp.get("status") != "ok":
        # a VENUE-side rejection (e.g. above wire_sym's own max leverage) -- worth central logging, unlike
        # the user-input cases below (below-minimum, over-cap, an IOC missing on slippage), which are
        # expected/user-fixable outcomes and stay a clean message to the user only, by design.
        error_log.log(f"leverage update rejected: {lev_resp}", event="place_order", category="venue",
                     severity="warning", address=address, detail={"leverage": leverage, "symbol": wire_sym})
        raise TradeError(f"could not set {leverage}x leverage for {wire_sym}: {lev_resp}")

    px = _mid(dex, wire_sym)
    qty = _order_qty(dex, wire_sym, notional_usd, px)   # szDecimals-rounded, $10-min-checked
    resp = ex.market_open(wire_sym, side == "buy", qty, None, slippage)
    if not _order_ok(resp):
        raise TradeError(f"order not filled by Hyperliquid: {str(resp)[:300]}")
    fill_qty, fill_px = _fill_from_resp(resp, qty, px)   # prefer HL's own real fill over the estimate
    return {"symbol": coin.strip().upper(), "dex": dex or "main", "side": side, "qty": fill_qty,
            "avg_px": fill_px, "leverage": int(leverage), "isolated": isolated}


def close_position(address: str, agent_key: str, dex: str, coin: str, slippage: float = 0.02) -> dict:
    """Fully close (reduce-only) the position in `coin`. HL's own market_close reads the CURRENT
    position size itself (sz=None default), so no local size tracking is needed here."""
    wire_sym = _wire_symbol(dex, coin)
    ex = _build_exchange(agent_key, address, dex)
    try:
        px_estimate = _mid(dex, wire_sym)
    except TradeError:
        px_estimate = 0.0   # fall through -- market_close still works without a pre-fetched estimate
    resp = ex.market_close(wire_sym, None, None, slippage)
    if not _order_ok(resp):
        raise TradeError(f"close not filled by Hyperliquid: {str(resp)[:300]}")
    fill_qty, fill_px = _fill_from_resp(resp, 0.0, px_estimate)
    return {"symbol": coin.strip().upper(), "dex": dex or "main", "qty": fill_qty, "avg_px": fill_px}
