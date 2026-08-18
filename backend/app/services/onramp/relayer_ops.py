"""relayer_ops.py — the OPERATOR's view of the bridge_relay contract: read its reserves and (manually) swap
accumulated USDC skims -> ETH to keep the gas reserve topped up. Reuses the exact same relayer client the
deposit path uses (services/onramp/hl_deposit._build_client), so the relayer key is sourced from the
process env (backend/.env), never from a CLI/argv. Read-mostly; `rebalance` is the ONE money-moving call and
is only reachable behind the admin-token gate in routes/relayer.py.

Economics recap (see bridge_relay/src/HLBridgeRelay.sol): every deposit skims a flat USDC fee into the
contract and refunds the relayer `topUpWei` of ETH, so the contract slowly gains USDC and bleeds ETH.
`rebalance(amountUsdcIn, slippage)` swaps some of that USDC back to ETH via Uniswap V3 (0.05% pool), refilling
the reserve. This module surfaces the numbers to decide WHEN, and performs the swap.
"""
from __future__ import annotations

from app.services.onramp import hl_deposit

USDC_DECIMALS = 6


def _client():
    # Raises hl_deposit.DepositUnavailable if the relayer/web3/bridge_relay aren't configured.
    return hl_deposit._build_client()


def reserves_summary() -> dict:
    """Everything the ops page shows: the contract's ETH reserve + how many more bridges it covers, the USDC
    skims sitting in the contract (and what they'd convert to in ETH right now), the per-bridge params, and
    the relayer key's own ETH gas float. All read-only calls."""
    c = _client()
    eth_wei, usdc_raw = c.reserves()
    topup_wei = c.contract.functions.topUpWei().call()
    skim_raw = c.get_skim_amount()
    relayer_addr = c.relayer_account.address
    relayer_eth_wei = c.w3.eth.get_balance(relayer_addr)

    # what the accumulated USDC skims would fetch in ETH at the current pool price (static quote, no gas)
    skims_as_eth_wei = 0
    if usdc_raw > 0:
        try:
            skims_as_eth_wei = c.quote_usdc_to_weth(usdc_raw)
        except Exception:  # noqa: BLE001 — a quote failure must not break the read
            skims_as_eth_wei = 0

    runway = (eth_wei // topup_wei) if topup_wei > 0 else None
    return {
        "contract": c.contract.address,
        "eth_reserve_wei": str(eth_wei),
        "eth_reserve": eth_wei / 1e18,
        "usdc_skims_raw": str(usdc_raw),
        "usdc_skims": usdc_raw / 10**USDC_DECIMALS,
        "skims_as_eth": skims_as_eth_wei / 1e18,
        "skim_per_bridge": skim_raw / 10**USDC_DECIMALS,
        "topup_eth": topup_wei / 1e18,
        "runway_deposits": runway,          # how many more bridges the ETH reserve alone can refund
        "relayer_address": relayer_addr,
        "relayer_eth": relayer_eth_wei / 1e18,
    }


def rebalance(amount_usd: float, slippage_bps: int = 200) -> dict:
    """Swap `amount_usd` of the contract's accumulated USDC skims into ETH (Uniswap V3, 0.05% pool), with an
    amountOutMinimum derived from a fresh on-chain quote × (1 − slippage). The contract reverts if you ask for
    more USDC than it holds, so this can't overspend. Returns the tx hash + refreshed reserves."""
    if amount_usd <= 0:
        raise ValueError("amount must be positive")
    if not (0 <= slippage_bps <= 5000):
        raise ValueError("slippage_bps must be between 0 and 5000")
    c = _client()
    amount_raw = int(round(amount_usd * 10**USDC_DECIMALS))
    held_raw = int(reserves_summary()["usdc_skims_raw"])
    if amount_raw > held_raw:
        raise ValueError(
            f"contract holds ${held_raw / 10**USDC_DECIMALS:.4f} USDC in skims, "
            f"but ${amount_usd:.4f} was requested")
    receipt = c.rebalance(amount_raw, slippage_bps)
    if receipt.get("status") != 1:
        raise RuntimeError("rebalance transaction reverted on-chain")
    tx = receipt["transactionHash"]
    return {
        "tx": tx.hex() if hasattr(tx, "hex") else str(tx),
        "amount_usd": round(amount_usd, 4),
        "reserves": reserves_summary(),
    }
