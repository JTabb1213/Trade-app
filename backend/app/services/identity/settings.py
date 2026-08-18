"""settings.py — account-level trading limits: the customizable per-account safety cap on manual perp
order size (routes/trade.py's place_order reads this instead of hl_trade's hardcoded default). One
number per ACCOUNT, shared across every book/wallet under it -- not per-wallet, since the point is
"how much can a UI mistake fire in one order", which doesn't vary by which wallet you're trading from.
"""
from __future__ import annotations

from app.services.identity.db import get_conn
from app.services.hl.hl_trade import MIN_NOTIONAL_USD

MAX_ORDER_USD_CEILING = 100_000.0   # sanity ceiling against a fat-fingered extra zero in the input


class SettingsError(Exception):
    """A user-fixable settings problem (out-of-range value)."""


def get_trading_limits(account_id: int) -> dict:
    conn = get_conn()
    try:
        row = conn.execute("SELECT max_order_usd FROM account WHERE id = ?", (account_id,)).fetchone()
        return {"max_order_usd": row["max_order_usd"] if row else None}
    finally:
        conn.close()


def set_max_order_usd(account_id: int, value: float) -> dict:
    """Raises SettingsError if `value` is outside [Hyperliquid's own order-size floor, MAX_ORDER_USD_CEILING]
    -- a lower cap would make every order rejected before it reaches this check at all, and the ceiling is
    just a sanity guard against fat-fingering an extra zero (this is the user's own money/cap, not a real
    security boundary)."""
    if value < MIN_NOTIONAL_USD:
        raise SettingsError(f"${value:.2f} is below Hyperliquid's own ${MIN_NOTIONAL_USD:.0f} order minimum "
                            "-- no order could ever go through")
    if value > MAX_ORDER_USD_CEILING:
        raise SettingsError(f"${value:.2f} is above this app's ${MAX_ORDER_USD_CEILING:,.0f} sanity ceiling")
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE account SET max_order_usd = ? WHERE id = ?", (value, account_id))
        return {"max_order_usd": value}
    finally:
        conn.close()
