"""
onchain.py — the "non-HL side" of a wallet's money: USDC held on Arbitrum in the wallet itself,
before it's deposited to Hyperliquid. A keyless, public read -- a plain JSON-RPC `eth_call` to
USDC's ERC-20 balanceOf, no web3 dependency and no signing key (mirrors bridge_relay's config, but
hand-rolls the one call it needs rather than pulling in the whole relayer client).

USDC on Arbitrum has 6 decimals, so the raw uint256 is divided by 1e6 to get a dollar amount.
"""
from __future__ import annotations

import requests

from app.core.config import ARBITRUM_RPC, ARBITRUM_USDC

_TIMEOUT = 10
# keccak256("balanceOf(address)")[:4] -- the ERC-20 balanceOf function selector.
_BALANCE_OF_SELECTOR = "0x70a08231"
_USDC_DECIMALS = 6


class OnchainBalanceError(Exception):
    pass


def get_usdc_balance(address: str) -> float:
    """USDC balance (in dollars) of `address` on Arbitrum. Raises OnchainBalanceError on any RPC or
    decode failure so the caller can report it per-source without failing the whole lookup."""
    addr = address.strip()
    if addr.startswith("0x"):
        addr = addr[2:]
    # ABI-encode balanceOf(address): selector + the 20-byte address left-padded to 32 bytes.
    data = _BALANCE_OF_SELECTOR + addr.rjust(64, "0")
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "eth_call",
        "params": [{"to": ARBITRUM_USDC, "data": data}, "latest"],
    }
    try:
        resp = requests.post(ARBITRUM_RPC, json=payload, timeout=_TIMEOUT)
        resp.raise_for_status()
        body = resp.json()
    except requests.exceptions.RequestException as e:
        raise OnchainBalanceError(f"could not reach Arbitrum RPC for {address}: {e}") from e
    except ValueError as e:
        raise OnchainBalanceError(f"malformed RPC response for {address}: {e}") from e

    if "error" in body:
        raise OnchainBalanceError(f"RPC error for {address}: {body['error']}")
    result = body.get("result")
    if not result or result == "0x":
        return 0.0
    try:
        return int(result, 16) / (10 ** _USDC_DECIMALS)
    except (TypeError, ValueError) as e:
        raise OnchainBalanceError(f"could not decode balance for {address}: {result!r}") from e
