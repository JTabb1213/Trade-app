"""hl_positions.py — live perp positions for one HL address, across every dex the account might hold
on (main + xyz, per HL_PERP_DEXES). Keyless, self-contained (its own `requests` call), same pattern as
hl_balance.py -- reading a position never needs a key, only PLACING/CLOSING one does (hl_trade.py)."""
from __future__ import annotations

import requests

from app.core.config import HL_API, HL_PERP_DEXES

_TIMEOUT = 10


class HLPositionsError(Exception):
    pass


def _post_info(body: dict, address: str) -> dict:
    try:
        resp = requests.post(f"{HL_API}/info", json=body, timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.RequestException as e:
        raise HLPositionsError(f"could not reach Hyperliquid for {address}: {e}") from e
    except ValueError as e:
        raise HLPositionsError(f"malformed response from Hyperliquid for {address}: {e}") from e


def get_positions(address: str) -> dict:
    """{"positions": [...], "withdrawable": float} across every dex this address might hold on. Each
    position: {symbol (dex prefix stripped), dex ("main"|"xyz"), side, size, entry_px, unrealized_pnl,
    liquidation_px, leverage, isolated, margin_used} -- straight off HL's own `clearinghouseState`,
    which already carries everything needed for display (no separate mark-price call required)."""
    positions: list[dict] = []
    withdrawable = 0.0
    for dex in HL_PERP_DEXES:
        body = {"type": "clearinghouseState", "user": address}
        if dex:
            body["dex"] = dex
        data = _post_info(body, address)
        withdrawable += float(data.get("withdrawable", 0) or 0)
        for ap in data.get("assetPositions", []):
            p = ap.get("position") or {}
            coin = p.get("coin", "")
            szi = float(p.get("szi", 0) or 0)
            if szi == 0:
                continue
            symbol = coin.split(":", 1)[-1] if ":" in coin else coin
            lev = p.get("leverage") or {}
            liq_px = p.get("liquidationPx")
            positions.append({
                "symbol": symbol,
                "dex": dex or "main",
                "side": "long" if szi > 0 else "short",
                "size": abs(szi),
                "entry_px": float(p.get("entryPx", 0) or 0),
                "unrealized_pnl": float(p.get("unrealizedPnl", 0) or 0),
                "liquidation_px": float(liq_px) if liq_px else None,
                "leverage": lev.get("value"),
                "isolated": lev.get("type") == "isolated",
                "margin_used": float(p.get("marginUsed", 0) or 0),
            })
    return {"positions": positions, "withdrawable": withdrawable}
