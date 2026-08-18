"""addresses.py — EVM wallet-address validation + normalization, shared by every route/service that takes
an address as input (routes/lookup.py, routes/me_activity.py, services/identity/wallets.py). One regex and
one lowercase rule defined in ONE place, instead of the copies that had drifted across those modules.

Lowercasing is the canonical form we store and compare: HL/Arbitrum addresses are case-insensitive (the
mixed-case EIP-55 checksum carries no extra identity), so folding to lowercase (1) stops the DB's
case-sensitive UNIQUE(address) from admitting the same wallet twice as `0xAbC…`/`0xabc…`, and (2) matches
how the portfolio collector, the Alchemy webhook, and the browser key-vault already compare — all lowercase.
"""
from __future__ import annotations

import re

_EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


def is_evm_address(value: str) -> bool:
    """True iff `value` is a well-formed 0x + 40-hex address (whitespace tolerated)."""
    return bool(_EVM_RE.match(value.strip()))


def normalize_evm_address(value: str) -> str:
    """The validated, lowercased canonical form. Raises ValueError on anything that isn't an address, so
    each caller turns it into its own 4xx (WalletError / HTTPException)."""
    v = value.strip()
    if not _EVM_RE.match(v):
        raise ValueError(f"'{value}' is not a valid 0x… wallet address")
    return v.lower()
