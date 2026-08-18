"""
hl_balance.py — live spot-balance read for a single HL address. Deliberately self-contained (its own
`requests` call, not the existing services/hyperliquid/service.py) because that module imports
live_strategies/all_shared/hl_client.py, which only exists on the VM (see memory: dataset/backend
notes) -- it can't be imported on a dev machine at all. This is a public, keyless read (HL's
`spotClearinghouseState`), the same shape of call the wallets feature actually needs: no address
resolution registry, no VM-only file, just a plain POST to a public endpoint.
"""
from __future__ import annotations

import requests

from app.core import error_log
from app.core.config import HL_API, HL_PERP_DEXES

_TIMEOUT = 10


class HLBalanceError(Exception):
    pass


def _post_info(body: dict, address: str) -> dict:
    try:
        resp = requests.post(f"{HL_API}/info", json=body, timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.RequestException as e:
        error_log.record(e, event="hl_info", category="network", address=address,
                         detail={"body_type": body.get("type")})
        raise HLBalanceError(f"could not reach Hyperliquid for {address}: {e}") from e
    except ValueError as e:
        error_log.record(e, event="hl_info", category="data", address=address,
                         detail={"body_type": body.get("type")})
        raise HLBalanceError(f"malformed response from Hyperliquid for {address}: {e}") from e


def get_spot_balances(address: str) -> dict:
    """Returns {"usdc": float, "balances": [{"coin", "total", "hold"}, ...]} for one address. USDC is
    pulled out separately since it's what funds every strategy; `balances` includes it too (so the UI
    can show "anything else spot" without a special case)."""
    data = _post_info({"type": "spotClearinghouseState", "user": address}, address)

    raw_balances = data.get("balances") or []
    balances = [
        {"coin": b.get("coin"), "total": float(b.get("total", 0) or 0), "hold": float(b.get("hold", 0) or 0)}
        for b in raw_balances
    ]
    usdc = next((b["total"] for b in balances if b["coin"] == "USDC"), 0.0)
    return {"usdc": usdc, "balances": balances}


def get_perp_summary(address: str) -> dict:
    """Total HL PERP collateral for one address, summed across every dex it might hold on (main +
    xyz stock-perp). Returns {"total": float, "by_dex": {"main": float, "xyz": float}}. `total` is
    the marginSummary.accountValue added up -- the full perp-account value (collateral + unrealized
    PnL), which is the number that actually reflects "money on HL perps" for a wallet. A wallet only
    ever holds on one of these in practice, but summing is correct and future-proof."""
    by_dex: dict[str, float] = {}
    total = 0.0
    for dex in HL_PERP_DEXES:
        body = {"type": "clearinghouseState", "user": address}
        if dex:                       # "" == main dex (no `dex` field); anything else is a builder dex
            body["dex"] = dex
        data = _post_info(body, address)
        account_value = float((data.get("marginSummary") or {}).get("accountValue", 0) or 0)
        by_dex[dex or "main"] = account_value
        total += account_value
    return {"total": total, "by_dex": by_dex}
