"""
hl_portfolio.py — a wallet's performance history over time, for the Robinhood-style chart.

The whole point: `pnl` here is DEPOSIT-ADJUSTED. Hyperliquid's portfolio endpoint returns, per time
window, both `accountValueHistory` (the raw balance -- jumps when you deposit/withdraw) and
`pnlHistory` (performance with external transfers netted out: pnl = accountValue - cumulative net
deposits). So a deposit bumps accountValue and cost basis by the same amount and pnl doesn't move --
exactly "the number changes but the performance line doesn't." We surface pnl as the default chart.

HL actually returns EIGHT windows: day/week/month/allTime (SPOT + every perp dex combined -- verified
acct6's allTime value == spot + xyz-perp) AND perpDay/perpWeek/perpMonth/perpAllTime (perp dexes only,
excluding spot). Both `account_value`/`pnl` (combined) and `perp_account_value`/`perp_pnl` (perp-only)
are exposed here so a caller can pick the right scope -- e.g. the Perps-domain chart wants perp_pnl,
not the combined figure, which would otherwise silently fold in spot/cash and mislabel itself.

Keyless public read -- reuses hl_balance's POST helper (same accounts/ HL layer).
"""
from __future__ import annotations

from app.services.hl.hl_balance import HLBalanceError, _post_info

__all__ = ["get_history", "HLBalanceError"]

# HL portfolio windows we expose, in UI order. Each maps to a 1D / 1W / 1M / ALL button.
_WINDOWS = ["day", "week", "month", "allTime"]
_PERP_WINDOW = {"day": "perpDay", "week": "perpWeek", "month": "perpMonth", "allTime": "perpAllTime"}


def _series(points: list) -> list[list]:
    """[[ts_ms:int, value:float], ...] from HL's [[ts, "value"], ...], tolerant of missing/None."""
    out = []
    for p in points or []:
        try:
            out.append([int(p[0]), float(p[1])])
        except (TypeError, ValueError, IndexError):
            continue
    return out


def get_history(address: str) -> dict:
    """{"windows": {window: {"account_value", "pnl", "perp_account_value", "perp_pnl"}}} for
    day/week/month/allTime. `pnl`/`account_value` are SPOT+PERP combined; `perp_*` are perp-dexes only.
    Both `pnl` variants are deposit-adjusted. Raises HLBalanceError if Hyperliquid is unreachable."""
    raw = _post_info({"type": "portfolio", "user": address}, address)  # [[window, data], ...]
    by_window = {w: data for w, data in raw} if isinstance(raw, list) else {}
    windows = {}
    for w in _WINDOWS:
        data = by_window.get(w) or {}
        perp_data = by_window.get(_PERP_WINDOW[w]) or {}
        windows[w] = {
            "account_value": _series(data.get("accountValueHistory")),
            "pnl": _series(data.get("pnlHistory")),
            "perp_account_value": _series(perp_data.get("accountValueHistory")),
            "perp_pnl": _series(perp_data.get("pnlHistory")),
        }
    return {"windows": windows}
