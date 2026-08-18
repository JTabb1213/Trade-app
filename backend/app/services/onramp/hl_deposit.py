"""hl_deposit.py — Deposit: gaslessly on-ramp Arbitrum USDC ONTO a Hyperliquid account via the
bridge_relay contract. This is the "get money ONTO HL" step that precedes Fund/Defund (the browser-signed
usd_transfer, which only moves money already ON HL between books).

Mechanics (see bridge_relay/src/HLBridgeRelay.sol, contract 0xAfA7…b79b1 on Arbitrum): the wallet's
OWNER key signs free, off-chain EIP-2612 permits; the RELAYER key (server-held, gas-payer only) submits
the on-chain transactions and pays all the gas, skimming a flat USDC fee. So the funding wallet never
needs ETH of its own.

Up to two owner signatures happen under the hood, both gas-free:
  1. (FIRST deposit for a wallet only) setStandingSkimAllowance — a one-time permit letting the contract
     pull its flat skim on every future bridge. Set to unlimited so it never needs redoing. Folded in
     automatically here: the owner key is already in-memory, so this extra free signature is invisible to
     the user, who sees a single "Deposit" action.
  2. (EVERY deposit) a fresh permit authorizing Hyperliquid's Bridge2 to pull the bulk amount, which
     Bridge2 credits to THIS wallet's OWN HL account — same-address by construction (the contract can't
     redirect the deposit elsewhere; that's exactly why funding is hub-and-spoke, not point-to-point).

The first successful deposit also ACTIVATES the wallet's HL account (HL activates a fresh account on its
first deposit) — so there's no separate activation step, and NO agent key is needed here (the agent key
is only for trading, hl_trade.py).

The owner key is TRANSIENT: passed per-deposit, used only to sign in-memory, never stored or logged."""
from __future__ import annotations

from app.core import config as cfg

USDC_DECIMALS = 6
BRIDGE2_MIN_USDC_RAW = 5_000_000          # Bridge2 silently no-ops below $5 (contract MIN_BRIDGE_DEPOSIT)
MAX_UINT256 = 2**256 - 1                   # "unlimited" standing skim allowance -> one-time-ever setup
DEPOSIT_DEADLINE_SECONDS = 30 * 60         # how long a browser-signed permit stays valid before it must be re-signed


class DepositError(Exception):
    """User-fixable: bad owner key, key doesn't control the wallet, below the Bridge2 minimum, not enough
    USDC on Arbitrum, or the chain/Bridge2 rejected it."""


class DepositUnavailable(DepositError):
    """Server-side: deposits aren't configured (no relayer key / web3 / bridge_relay) or the RPC is
    unreachable. A subclass so the route can answer 503 rather than blaming the user's input."""


def _usd_to_raw(amount_usd: float) -> int:
    return int(round(amount_usd * 10**USDC_DECIMALS))


def _raw_to_usd(raw: int) -> float:
    return raw / 10**USDC_DECIMALS


def _build_client():
    """Lazily import the bridge_relay package + web3 and build a relayer client. Lazy on purpose: the rest
    of the backend is read-only and must boot even without web3 installed — only /deposit needs it."""
    if not cfg.RELAYER_PRIVATE_KEY:
        raise DepositUnavailable("deposits aren't configured on this server "
                                 "(RELAYER_PRIVATE_KEY is not set in backend/.env)")
    import sys
    if str(cfg.BRIDGE_RELAY_DIR) not in sys.path:
        sys.path.insert(0, str(cfg.BRIDGE_RELAY_DIR))
    try:
        from relayer.client import BridgeRelayClient
        from relayer.config import load_config
    except Exception as e:  # noqa: BLE001 -- web3 missing or bridge_relay not shipped alongside
        raise DepositUnavailable(f"deposit dependencies unavailable ({e}); "
                                 "install web3 and ship bridge_relay/ with the backend") from e
    try:
        conf = load_config(str(cfg.BRIDGE_RELAY_CONFIG))
        return BridgeRelayClient(conf, cfg.RELAYER_PRIVATE_KEY)
    except Exception as e:  # noqa: BLE001 -- RPC unreachable / bad config
        raise DepositUnavailable(f"can't reach the bridge relay: {e}") from e


# ----------------------------------------------------------------------------------------------------------
# Browser-signed deposit (owner key never reaches this server) — a two-step prepare/submit flow.
# `prepare_deposit` gathers everything the browser needs to build + sign the EIP-2612
# permits itself (nonce, DOMAIN_SEPARATOR, the fee split, whether the one-time setup is still needed);
# `submit_deposit` takes the resulting signatures and relays them on-chain via the RELAYER key. The server
# never sees the owner key — only signatures, which authorize exactly one action and can't be repurposed.
# ----------------------------------------------------------------------------------------------------------
def _hex_to_int(h: str) -> int:
    return int(h, 16)


def prepare_deposit(address: str, total_usd: float) -> dict:
    """Compute everything the BROWSER needs to sign the deposit permits itself. Validates the $5 Bridge2
    minimum and the wallet's on-chain USDC balance up front, so the user isn't asked to sign a permit that
    can't land. Reads the current USDC nonce + DOMAIN_SEPARATOR and whether the one-time skim-allowance
    setup is still needed. NO signing and NO owner key here."""
    import time

    client = _build_client()
    checksum = client.w3.to_checksum_address(address)

    try:
        skim_raw = client.get_skim_amount()
    except Exception as e:  # noqa: BLE001
        raise DepositUnavailable(f"couldn't read the fee from the bridge contract: {e}") from e

    total_raw = _usd_to_raw(total_usd)
    bulk_raw = total_raw - skim_raw
    if bulk_raw < BRIDGE2_MIN_USDC_RAW:
        raise DepositError(
            f"${total_usd:.2f} minus the ${_raw_to_usd(skim_raw):.2f} fee leaves "
            f"${_raw_to_usd(bulk_raw):.2f}, below Hyperliquid's $5 deposit minimum — send more.")

    try:
        bal_raw = client.usdc.functions.balanceOf(checksum).call()
    except Exception as e:  # noqa: BLE001
        raise DepositUnavailable(f"couldn't read the wallet's USDC balance: {e}") from e
    if bal_raw < total_raw:
        raise DepositError(f"wallet holds ${_raw_to_usd(bal_raw):.2f} USDC on Arbitrum but "
                           f"${total_usd:.2f} was requested")

    try:
        allowance_raw = client.usdc.functions.allowance(checksum, client.contract.address).call()
        nonce = client.usdc.functions.nonces(checksum).call()
        domain_separator = client.usdc.functions.DOMAIN_SEPARATOR().call()
    except Exception as e:  # noqa: BLE001
        raise DepositUnavailable(f"couldn't read the wallet's permit state: {e}") from e

    need_setup = allowance_raw < skim_raw
    deadline = int(time.time()) + DEPOSIT_DEADLINE_SECONDS

    return {
        "address": checksum,
        "domain_separator": "0x" + bytes(domain_separator).hex(),
        "deadline": str(deadline),
        "need_setup": need_setup,
        # the setup permit consumes nonce N; the bridge permit then uses N+1 (single-use, ordered)
        "nonce_setup": str(nonce),
        "nonce_bridge": str(nonce + (1 if need_setup else 0)),
        "bulk_raw": str(bulk_raw),
        "max_uint256": str(MAX_UINT256),
        # addresses the browser must sign as spenders — returned so it can VERIFY them against its own
        # hardcoded constants before signing (defense in depth), never to be trusted blindly.
        "relay_address": client.contract.address,
        "bridge2_address": client.bridge2_address,
        "usdc_address": client.usdc.address,
        "fee_usd": round(_raw_to_usd(skim_raw), 2),
        "deposited_usd": round(_raw_to_usd(bulk_raw), 2),
    }


def submit_deposit(address: str, total_usd: float, deadline: int, need_setup: bool,
                   setup_sig: dict | None, bridge_sig: dict) -> dict:
    """Relay the browser-signed deposit permits on-chain: the one-time skim-allowance setup (if still
    needed) then the bridge. Re-derives the fee split and re-checks the setup state so a stale plan is
    rejected rather than reverting opaquely. Each sig is {"r","s" (0x-hex), "v" (int)}."""
    client = _build_client()
    checksum = client.w3.to_checksum_address(address)

    try:
        skim_raw = client.get_skim_amount()
    except Exception as e:  # noqa: BLE001
        raise DepositUnavailable(f"couldn't read the fee from the bridge contract: {e}") from e

    total_raw = _usd_to_raw(total_usd)
    bulk_raw = total_raw - skim_raw
    if bulk_raw < BRIDGE2_MIN_USDC_RAW:
        raise DepositError(
            f"${total_usd:.2f} minus the ${_raw_to_usd(skim_raw):.2f} fee leaves "
            f"${_raw_to_usd(bulk_raw):.2f}, below Hyperliquid's $5 deposit minimum — send more.")

    try:
        allowance_raw = client.usdc.functions.allowance(checksum, client.contract.address).call()
    except Exception as e:  # noqa: BLE001
        raise DepositUnavailable(f"couldn't read the skim allowance: {e}") from e
    if (allowance_raw < skim_raw) != need_setup:
        raise DepositError("the wallet's setup state changed since you started — please retry the deposit")
    if need_setup and setup_sig is None:
        raise DepositError("missing the one-time setup signature — please retry the deposit")

    setup_tx = None
    if need_setup and setup_sig is not None:
        try:
            r = client.setup_wallet_signed(checksum, MAX_UINT256, int(deadline),
                                           int(setup_sig["v"]), _hex_to_int(setup_sig["r"]),
                                           _hex_to_int(setup_sig["s"]))
        except Exception as e:  # noqa: BLE001
            raise DepositError(f"the one-time setup transaction failed: {e}") from e
        if r.get("status") != 1:
            raise DepositError("the one-time skim-allowance transaction reverted on-chain")
        setup_tx = r["transactionHash"].hex()

    try:
        r = client.bridge_signed(checksum, bulk_raw, int(deadline),
                                 int(bridge_sig["v"]), _hex_to_int(bridge_sig["r"]),
                                 _hex_to_int(bridge_sig["s"]))
    except Exception as e:  # noqa: BLE001
        raise DepositError(f"the deposit transaction failed: {e}") from e
    if r.get("status") != 1:
        raise DepositError("the deposit transaction reverted on-chain — nothing was deposited")

    return {
        "address": checksum,
        "total_usd": round(_raw_to_usd(total_raw), 2),
        "fee_usd": round(_raw_to_usd(skim_raw), 2),
        "deposited_usd": round(_raw_to_usd(bulk_raw), 2),
        "first_deposit": setup_tx is not None,
        "setup_tx": setup_tx,
        "bridge_tx": r["transactionHash"].hex(),
    }
