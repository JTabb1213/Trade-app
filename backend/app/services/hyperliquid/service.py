"""
hl_service.py — talks to Hyperliquid on behalf of the routes. All HL-specific logic (resolving an
account's address, calling the public info API, shaping the response) lives here so routes stay
thin: parse the request, call a service function, return what it gives back.
"""
from __future__ import annotations

import sys
from typing import Optional

from app.core.config import ACCOUNT_DEX, ACCOUNTS, HL_API, LIVE_STRATEGIES, read_env_value

sys.path.insert(0, str(LIVE_STRATEGIES / "all_shared"))
from hl_client import HLInfo                                            # noqa: E402

_info = HLInfo(api=HL_API)
_address_cache: dict[str, str] = {}


class UnknownAccountError(Exception):
    pass


def resolve_address(account: str) -> str:
    if account in _address_cache:
        return _address_cache[account]
    env_path = ACCOUNTS.get(account)
    if env_path is None:
        raise UnknownAccountError(f"unknown account '{account}' (known: {', '.join(ACCOUNTS)})")
    address = read_env_value(env_path, "HL_ACCOUNT_ADDRESS")
    if address is None:
        raise UnknownAccountError(f"no HL_ACCOUNT_ADDRESS found in {env_path}")
    _address_cache[account] = address
    return address


def list_accounts() -> list[str]:
    return sorted(ACCOUNTS)


def get_fills(account: str, limit: Optional[int] = None) -> list[dict]:
    address = resolve_address(account)
    fills = _info.user_fills(address) or []
    fills.sort(key=lambda f: f.get("time", 0), reverse=True)   # most recent first
    return fills[:limit] if limit else fills


def get_account_state(account: str) -> dict:
    """clearinghouseState on whichever dex the account's margin actually lives on (None = main dex;
    "xyz" for the stock-perp bots -- see ACCOUNT_DEX), plus spot USDC merged in as total_equity: the
    stock bots' own pre-trade check treats spot-free + dex-margin as one pool of available capital,
    so a dashboard that only reads the dex clearinghouse would silently show $0 for real money."""
    address = resolve_address(account)
    dex = ACCOUNT_DEX.get(account)
    state = _info.clearinghouse_state(address, dex=dex)
    spot_free = _info.free_usdc(address)
    dex_equity = float((state.get("marginSummary") or {}).get("accountValue", 0) or 0)
    state["spot_free_usdc"] = spot_free
    state["total_equity"] = round(dex_equity + spot_free, 6)
    return state
