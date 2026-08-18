"""
wallet_overview.py — the "look up a wallet address" feature: given one public address, return which
strategy (if any) it's subscribed to plus a complete picture of where its money is:
  - on-chain USDC  (Arbitrum, the NON-HL side -- money in the wallet, not yet on HL)
  - HL spot USDC   (Hyperliquid's spot side)
  - HL perp        (Hyperliquid perp account value, summed across main + xyz dexes)

Login-less and read-only: it never touches a signing key (all three balances are public reads) and
never writes. Spans two domains -- accounts.db subscriptions (services/subscriptions.py) and the
live balance readers (services/hl/*) -- so it lives one level up, orchestrating both.

FAIL-SOFT per source: each of the three balance reads is isolated, so if Hyperliquid or the Arbitrum
RPC is briefly unreachable the lookup still returns the subscription info and whichever balances did
come back, with a per-source note in `errors` rather than failing the whole request. The subscription
read is already fail-soft to [] in services/subscriptions.py.
"""
from __future__ import annotations

from app.services.lookup import subscriptions
from app.services.hl import hl_balance
from app.services.onramp import onchain


def lookup(address: str) -> dict:
    subs = subscriptions.subscriptions_for_address(address)

    balances: dict[str, object] = {
        "onchain_usdc": None,
        "hl_spot_usdc": None,
        "hl_perp": None,
        "hl_perp_by_dex": None,
    }
    errors: dict[str, str] = {}

    try:
        balances["onchain_usdc"] = onchain.get_usdc_balance(address)
    except onchain.OnchainBalanceError as e:
        errors["onchain_usdc"] = str(e)

    try:
        balances["hl_spot_usdc"] = hl_balance.get_spot_balances(address)["usdc"]
    except hl_balance.HLBalanceError as e:
        errors["hl_spot_usdc"] = str(e)

    try:
        perp = hl_balance.get_perp_summary(address)
        balances["hl_perp"] = perp["total"]
        balances["hl_perp_by_dex"] = perp["by_dex"]
    except hl_balance.HLBalanceError as e:
        errors["hl_perp"] = str(e)

    # A convenience grand total, but only when every piece is present -- summing across a failed
    # (None) read would silently understate the wallet, so leave it None and let the UI show the
    # per-source values it does have.
    parts = [balances["onchain_usdc"], balances["hl_spot_usdc"], balances["hl_perp"]]
    balances["total"] = sum(parts) if all(p is not None for p in parts) else None

    result: dict[str, object] = {
        "address": address,
        "subscriptions": subs,
        "balances": balances,
    }
    if errors:
        result["errors"] = errors
    return result
