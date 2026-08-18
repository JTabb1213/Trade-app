"""routes/webhooks.py — inbound webhooks from third-party services, currently just Alchemy's Address
Activity notification (Notify API) for a wallet's Arbitrum on-chain balance. NOT user-session-gated (the
caller is Alchemy's server, not a logged-in account) -- authenticated instead by verifying Alchemy's
HMAC-SHA256 signature over the raw request body, the same shared-secret idea routes/relayer.py uses for
its own operator surface (X-Admin-Token + hmac.compare_digest), just signature- instead of token-based
since the payload itself needs to be provably unmodified in transit, not just paired with a static secret.

Disabled (503) until ALCHEMY_WEBHOOK_SIGNING_KEY is set in backend/.env -- same "off until configured"
default as RELAYER_ADMIN_TOKEN, so this route is safe to deploy before the webhook exists on Alchemy's
side. Address registration is MANUAL for now (via Alchemy's own dashboard, not this app) -- adding a new
wallet here doesn't yet register it with Alchemy; that's a deliberate v1 scope choice, not an oversight.

This must be reachable on the PUBLIC instance (aa-demo/euitrades.xyz) -- aa-dashboard-backend (:8000) is
SSH-tunnel-only and Alchemy can't reach it. Both share the same portfolio.db, so a reconcile landing here
is visible everywhere regardless of which frontend/tunnel is being viewed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, HTTPException, Request

from app.core import config as cfg
from app.core import error_log
from app.services.identity import wallets as wallets_service

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
log = logging.getLogger("webhooks")


def _verify_signature(raw_body: bytes, signature: str | None) -> None:
    if not cfg.ALCHEMY_WEBHOOK_SIGNING_KEY:
        raise HTTPException(status_code=503,
                            detail="Alchemy webhook not enabled (ALCHEMY_WEBHOOK_SIGNING_KEY is unset)")
    if not signature:
        raise HTTPException(status_code=401, detail="missing signature")
    expected = hmac.new(cfg.ALCHEMY_WEBHOOK_SIGNING_KEY.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=401, detail="bad signature")


def _extract_addresses(payload: dict) -> set[str]:
    """Every from/to address mentioned in an Address Activity payload, lowercased. Defensive: Alchemy's
    exact field names get confirmed against a real test event before this is relied on live -- any shape
    surprise just yields an empty set (nothing to reconcile), never an error that could reject the
    webhook and trigger needless Alchemy retries."""
    out: set[str] = set()
    try:
        for ev in (payload.get("event") or {}).get("activity", []):
            for key in ("fromAddress", "toAddress"):
                addr = ev.get(key)
                if addr:
                    out.add(addr.lower())
    except (AttributeError, TypeError):
        error_log.log(f"unrecognized Alchemy webhook payload shape: {str(payload)[:300]}",
                     event="alchemy_webhook_parse", category="data", severity="warning",
                     route="/webhooks/alchemy/address-activity")
        log.warning("unrecognized Alchemy webhook payload shape: %s", str(payload)[:300])
    return out


def _reconcile_now_background(addresses: set[str]) -> None:
    """Fire a reconcile thread per address, then wait on all of them against ONE shared 6s deadline rather
    than 6s EACH serially (L5) -- a single payload naming N tracked addresses (e.g. a batch of transfers
    landing in the same block) previously blocked up to N*6s before answering Alchemy, one join() at a time.
    Every thread starts immediately (they run concurrently -- reconcile_address_now is I/O-bound, mostly
    waiting on HL), and each join() below only waits out the deadline's REMAINING budget, so the total wall
    time this function can take is bounded at ~6s regardless of N. A thread still running past the shared
    deadline is left to finish in the background (daemon=True, matches routes/trade.py's own
    _reconcile_after_trade bounded-best-effort pattern) -- Alchemy still gets its 200 promptly either way."""
    import threading
    import time

    from app.services.portfolio import collector
    deadline = time.monotonic() + 6.0
    threads = [
        threading.Thread(target=collector.reconcile_address_now, args=(addr,),
                         kwargs={"force_activity": True}, daemon=True)
        for addr in addresses
    ]
    for t in threads:
        t.start()
    for t in threads:
        remaining = deadline - time.monotonic()
        if remaining > 0:
            t.join(timeout=remaining)


@router.post("/alchemy/address-activity")
async def alchemy_address_activity(request: Request) -> dict:
    """Alchemy notifies us the instant a WATCHED address sends/receives anything on Arbitrum -- reconciles
    that address immediately instead of waiting on the collector's normal ~60s poll. Only addresses this
    app already tracks (wallets_service.all_hl_addresses()) are reconciled; an unrelated counterparty
    address in the same payload (e.g. whoever sent US the money) is ignored. Always 200s a signature-
    verified request, even one with nothing to reconcile, so Alchemy never retries a webhook that in fact
    succeeded."""
    raw_body = await request.body()
    _verify_signature(raw_body, request.headers.get("x-alchemy-signature"))

    try:
        payload = json.loads(raw_body)
    except ValueError:
        raise HTTPException(status_code=400, detail="malformed JSON body")

    tracked = {a.lower() for a in wallets_service.all_hl_addresses()}
    hit = _extract_addresses(payload) & tracked
    _reconcile_now_background(hit)
    return {"ok": True, "reconciled": len(hit)}
