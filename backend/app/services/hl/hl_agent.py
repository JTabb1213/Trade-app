"""hl_agent.py — validate that a pasted HL agent (API) key is actually approved to trade for a given
account address, BEFORE we store it. Uses HL's public `extraAgents` info query (keyless read, same
self-contained style as hl_balance.py — its own `requests` call, no VM-only bot imports).

This is the onboard gate: confirm the agent→account binding up front, so a wrong / expired / typo'd
key is rejected at "Enable trading" rather than silently at the first order. An agent key can only ever
TRADE, never withdraw or transfer (proven in db/verify_hl_transfer_mechanics.py: HL routes any transfer
to the SIGNER's own address, and an agent has no funds)."""
from __future__ import annotations

import time

import eth_account
import requests

from app.core.config import HL_API

_TIMEOUT = 10


class AgentValidationError(Exception):
    """The pasted key isn't a valid, approved, unexpired agent for the account — a user-fixable 400."""


def agent_address(agent_key: str) -> str:
    """The public address of the agent keypair. Raises AgentValidationError on a malformed key."""
    try:
        return eth_account.Account.from_key(agent_key.strip()).address
    except Exception as e:  # noqa: BLE001 -- bad key material
        raise AgentValidationError(f"that doesn't look like a valid private key: {e}") from e


def validate_agent(account_address: str, agent_key: str) -> str:
    """Return the agent's address iff `agent_key` is a currently-approved, unexpired agent for
    `account_address`; otherwise raise AgentValidationError. Checks HL's `extraAgents` list (address
    match, case-insensitive) plus each agent's `validUntil` expiry."""
    agent = agent_address(agent_key)
    try:
        r = requests.post(f"{HL_API}/info", json={"type": "extraAgents", "user": account_address}, timeout=_TIMEOUT)
        r.raise_for_status()
        agents = r.json() or []
    except requests.exceptions.RequestException as e:
        raise AgentValidationError(f"couldn't reach Hyperliquid to verify the agent: {e}") from e
    except ValueError as e:
        raise AgentValidationError(f"malformed response from Hyperliquid: {e}") from e

    now_ms = time.time() * 1000
    for a in agents:
        if str(a.get("address", "")).lower() == agent.lower():
            valid_until = a.get("validUntil")
            if valid_until is not None and valid_until < now_ms:
                raise AgentValidationError(
                    f"agent {agent} is approved for this account but has EXPIRED — re-approve it in the HL UI."
                )
            return agent
    raise AgentValidationError(
        f"agent {agent} is not an approved agent for {account_address}. "
        "Approve this API/agent wallet for the account in the Hyperliquid UI first, then paste its key."
    )
