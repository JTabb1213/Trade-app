"""hl_send.py — Send: gaslessly move Arbitrum USDC from a user's sub-account address to ANY external
Arbitrum address, without the sending wallet ever needing ETH. This is the off-ramp hop that completes the
cash lifecycle (receive → fund HL → trade → withdraw to cash → SEND out).

Mechanism: USDC's own EIP-3009 `transferWithAuthorization`. The wallet's OWNER key signs free, off-chain
authorizations (in the BROWSER only — never here); the RELAYER key (server-held, gas-payer only) submits them
on-chain and pays the gas — the same non-custodial "browser signs, server relays, relayer pays gas" shape as
Deposit. Native Arbitrum USDC (0xaf88…5831, Circle's FiatTokenV2_2) implements EIP-3009, so no contract of
ours is involved in the move itself.

The FEE (SEND_FEE_USD): a plain transferWithAuthorization pays one recipient the full amount, so to skim a
fee we sign TWO authorizations — one paying the recipient (amount − fee) and one paying the BRIDGE CONTRACT
the fee. Routing the fee into the bridge contract lets its existing rebalance() swap it to ETH and keep the
relayer's gas float funded (same pot as deposit skims); the relayer never custodies the money. Both
authorizations are signed together in the browser (one click); the relayer submits the recipient transfer
FIRST — the thing the user cares about — then the fee, so a fee hiccup can never cost the user their send."""
from __future__ import annotations

import logging
import secrets
import time

from app.core import config as cfg
from app.services.onramp import hl_deposit

log = logging.getLogger("hl_send")

USDC_DECIMALS = 6
SEND_DEADLINE_SECONDS = 30 * 60   # how long a browser-signed authorization stays valid before it must be re-signed


class SendError(Exception):
    """User-fixable: bad recipient, amount at/below the fee, not enough USDC on Arbitrum, or chain rejection."""


class SendUnavailable(SendError):
    """Server-side: sends aren't configured (no relayer key / web3 / bridge_relay) or the RPC is
    unreachable. A subclass so the route can answer 503 rather than blaming the user's input."""


def _usd_to_raw(amount_usd: float) -> int:
    return int(round(amount_usd * 10**USDC_DECIMALS))


def _raw_to_usd(raw: int) -> float:
    return raw / 10**USDC_DECIMALS


def _build_client():
    """Reuse the exact relayer client the deposit path builds (relayer key from env, never argv)."""
    try:
        return hl_deposit._build_client()
    except hl_deposit.DepositUnavailable as e:
        raise SendUnavailable(str(e)) from e


def _split(amount_usd: float) -> tuple[int, int, int]:
    """(total_raw, recipient_raw, fee_raw): total debited, what the recipient gets, and the flat skim. The
    recipient must be left something after the fee."""
    total_raw = _usd_to_raw(amount_usd)
    fee_raw = _usd_to_raw(cfg.SEND_FEE_USD)
    if total_raw <= fee_raw:
        raise SendError(f"amount must be more than the ${cfg.SEND_FEE_USD:.2f} fee")
    return total_raw, total_raw - fee_raw, fee_raw


def prepare_send(address: str, to: str, amount_usd: float) -> dict:
    """Everything the BROWSER needs to sign the TWO EIP-3009 authorizations (recipient + fee): the exact
    domain (read live from the token), two fresh random 32-byte nonces, the shared validity window, and the
    split. Validates the recipient and the on-chain USDC balance up front so the user isn't asked to sign
    something that can't land. NO signing and NO owner key here."""
    client = _build_client()
    try:
        frm = client.w3.to_checksum_address(address)
    except Exception as e:  # noqa: BLE001
        raise SendError(f"invalid sending address: {e}") from e
    try:
        dest = client.w3.to_checksum_address(to)
    except Exception as e:  # noqa: BLE001
        raise SendError(f"invalid recipient address: {e}") from e
    if dest == frm:
        raise SendError("the recipient is the same as the sending wallet")

    total_raw, recipient_raw, fee_raw = _split(amount_usd)

    try:
        bal_raw = client.usdc_balance(frm)
    except Exception as e:  # noqa: BLE001
        raise SendUnavailable(f"couldn't read the wallet's USDC balance: {e}") from e
    if bal_raw < total_raw:
        raise SendError(f"wallet holds ${_raw_to_usd(bal_raw):.2f} USDC on Arbitrum but "
                        f"${amount_usd:.2f} was requested")

    try:
        domain = client.usdc_domain()
        domain_separator = client.usdc_domain_separator()
    except Exception as e:  # noqa: BLE001
        raise SendUnavailable(f"couldn't read the USDC EIP-712 domain: {e}") from e

    valid_after = 0
    valid_before = int(time.time()) + SEND_DEADLINE_SECONDS
    return {
        "from": frm,
        "to": dest,
        "recipient_value_raw": str(recipient_raw),
        "fee_value_raw": str(fee_raw),
        "fee_recipient": client.contract.address,   # the bridge contract — the fee's sink (funds the relayer)
        "valid_after": str(valid_after),
        "valid_before": str(valid_before),
        "nonce_recipient": "0x" + secrets.token_bytes(32).hex(),   # EIP-3009 nonces are RANDOM bytes32
        "nonce_fee": "0x" + secrets.token_bytes(32).hex(),
        "domain": {
            "name": domain["name"],
            "version": domain["version"],
            "chainId": domain["chain_id"],
            "verifyingContract": domain["verifying_contract"],
        },
        "domain_separator": "0x" + bytes(domain_separator).hex(),
        "usdc_address": client.usdc.address,
        "amount_usd": round(_raw_to_usd(total_raw), 2),      # total debited
        "fee_usd": round(_raw_to_usd(fee_raw), 2),
        "sent_usd": round(_raw_to_usd(recipient_raw), 2),    # what the recipient receives
    }


def _nonce_bytes(nonce: str) -> bytes:
    raw = nonce[2:] if nonce.startswith("0x") else nonce
    try:
        b = bytes.fromhex(raw)
    except ValueError as e:
        raise SendError("bad authorization nonce") from e
    if len(b) != 32:
        raise SendError("bad authorization nonce")
    return b


def _sig_ints(sig: dict) -> tuple[int, int, int]:
    try:
        return int(sig["r"], 16), int(sig["s"], 16), int(sig["v"])
    except (KeyError, TypeError, ValueError) as e:
        raise SendError("malformed signature") from e


def submit_send(address: str, to: str, amount_usd: float, valid_after: int, valid_before: int,
                nonce_recipient: str, nonce_fee: str, sig_recipient: dict, sig_fee: dict) -> dict:
    """Relay the two browser-signed authorizations via the RELAYER key. Re-derives the split + re-checks the
    balance so a stale plan is rejected cleanly. The RECIPIENT transfer is submitted first and MUST land
    (else nothing was sent); the fee transfer is attempted after and, if it fails, is logged but does not
    fail the send — the user's money already went where they intended."""
    client = _build_client()
    frm = client.w3.to_checksum_address(address)
    dest = client.w3.to_checksum_address(to)
    total_raw, recipient_raw, fee_raw = _split(amount_usd)

    try:
        bal_raw = client.usdc_balance(frm)
    except Exception as e:  # noqa: BLE001
        raise SendUnavailable(f"couldn't read the wallet's USDC balance: {e}") from e
    if bal_raw < total_raw:
        raise SendError(f"wallet holds ${_raw_to_usd(bal_raw):.2f} USDC on Arbitrum but "
                        f"${amount_usd:.2f} was requested")

    nr = _nonce_bytes(nonce_recipient)
    nf = _nonce_bytes(nonce_fee)
    r1, s1, v1 = _sig_ints(sig_recipient)
    r2, s2, v2 = _sig_ints(sig_fee)

    # 1) the recipient transfer — the money the user cares about. Must succeed.
    try:
        rec = client.transfer_with_authorization_signed(
            frm, dest, recipient_raw, int(valid_after), int(valid_before), nr, v1, r1, s1)
    except Exception as e:  # noqa: BLE001
        raise SendError(f"the send transaction failed: {e}") from e
    if rec.get("status") != 1:
        raise SendError("the send transaction reverted on-chain — nothing was sent")
    tx = rec["transactionHash"]
    tx_hex = tx.hex() if hasattr(tx, "hex") else str(tx)

    # 2) the fee transfer — into the bridge contract. Best-effort: a failure here doesn't undo the send.
    fee_tx_hex = None
    try:
        fee_recipient = client.w3.to_checksum_address(client.contract.address)
        fr = client.transfer_with_authorization_signed(
            frm, fee_recipient, fee_raw, int(valid_after), int(valid_before), nf, v2, r2, s2)
        if fr.get("status") == 1:
            ftx = fr["transactionHash"]
            fee_tx_hex = ftx.hex() if hasattr(ftx, "hex") else str(ftx)
        else:
            log.warning("send fee transfer reverted for %s (send tx %s); not charging the fee", frm, tx_hex)
    except Exception as e:  # noqa: BLE001 — the send already landed; never fail it over the fee
        log.warning("send fee transfer failed for %s (send tx %s): %s", frm, tx_hex, e)

    return {
        "from": frm,
        "to": dest,
        "amount_usd": round(_raw_to_usd(total_raw), 2),
        "sent_usd": round(_raw_to_usd(recipient_raw), 2),
        "fee_usd": round(_raw_to_usd(fee_raw), 2) if fee_tx_hex else 0.0,
        "tx": tx_hex,
        "fee_tx": fee_tx_hex,
    }
