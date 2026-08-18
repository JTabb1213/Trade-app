"""alchemy_notify.py — keeps the Alchemy Address Activity webhook's watch list in sync with this app's
own tracked HL/Arbitrum wallets, so a new wallet gets instant balance updates (routes/webhooks.py) without
a manual step in Alchemy's dashboard. Uses a THIRD, separate Alchemy credential from the RPC key
(bridge_relay/relayer's rpc_url) and the webhook's own signing key (routes/webhooks.py) -- this one
authenticates account-level Notify API calls that can MODIFY webhook config, not just read chain data or
verify a payload's authenticity.

Fail-soft by design, same as every other external call in this app: this is a nice-to-have layered on top
of the always-working ~60s collector poll, never a hard dependency -- a hiccup reaching Alchemy must never
block adding or removing a wallet. Unset credentials -> a silent no-op (addresses stay manually managed
in Alchemy's dashboard, exactly the behavior before this module existed).
"""
from __future__ import annotations

import logging

import requests

from app.core import config as cfg
from app.core import error_log

_UPDATE_API = "https://dashboard.alchemy.com/api/update-webhook-addresses"
_TIMEOUT = 10
log = logging.getLogger("alchemy_notify")


def _patch(addresses_to_add: list[str], addresses_to_remove: list[str]) -> None:
    if not cfg.ALCHEMY_NOTIFY_AUTH_TOKEN or not cfg.ALCHEMY_WEBHOOK_ID:
        return   # not configured -- addresses stay manual, same as before this feature existed
    try:
        r = requests.patch(
            _UPDATE_API,
            json={"webhook_id": cfg.ALCHEMY_WEBHOOK_ID, "addresses_to_add": addresses_to_add,
                 "addresses_to_remove": addresses_to_remove},
            headers={"X-Alchemy-Token": cfg.ALCHEMY_NOTIFY_AUTH_TOKEN, "Content-Type": "application/json"},
            timeout=_TIMEOUT,
        )
        r.raise_for_status()
    except requests.exceptions.RequestException as e:
        resp = getattr(e, "response", None)
        error_log.record(
            e, event="alchemy_address_update", category="network",
            detail={"addresses_to_add": addresses_to_add, "addresses_to_remove": addresses_to_remove,
                   "status_code": resp.status_code if resp is not None else None,
                   "response_body": resp.text[:500] if resp is not None else None},
        )
        log.warning("Alchemy Notify address update failed (add=%s remove=%s): %s",
                   addresses_to_add, addresses_to_remove, e)


def add_address(address: str) -> None:
    """Register `address` with the webhook. Idempotent on Alchemy's side -- safe to call even if it's
    already watched (e.g. the same address added to a second book)."""
    _patch([address], [])


def remove_address(address: str) -> None:
    """Unregister `address` from the webhook. The CALLER is responsible for having already confirmed no
    other tracked wallet still needs it -- addresses are tracked address-domain-wide, not per wallet row
    (see wallets_service.all_hl_addresses's own docstring), so the same address can be shared across
    multiple wallet rows/accounts. See routes/wallets.py's _deregister_if_orphaned."""
    _patch([], [address])
