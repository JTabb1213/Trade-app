"""collector.py — the standalone HL price collector. Holds ONE WebSocket to Hyperliquid and subscribes to
`allMids` on every dex we chart from — the MAIN perp dex (crypto) plus `xyz` and `mkts` (stock/commodity/index
perps) — merging them into one snapshot written to the shared PriceStore (local Redis on the VM). Keys are
dex-qualified for the non-main dexes ('xyz:AAPL', 'mkts:US500'), bare for main ('BTC'), so they never collide.
One connection serves every dashboard user; the browser never touches HL, and a WS subscription doesn't
consume HL's REST weight budget. This is the LIVE TIP for the chart (crypto + stocks/commodities alike).

Runs as its own service (systemd: aa-price-collector), separate from the backend. Auto-reconnects with
backoff and sends an app-level ping every 30s (HL drops idle sockets). Run: `python -m app.services.prices.collector`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

import websockets

from app.core import error_log
from app.services.prices.store import make_store

HL_WS_URL = "wss://api.hyperliquid.xyz/ws"
_PING_SECS = 30
_RECONNECT_BACKOFF = (1, 2, 5, 10, 20, 30)   # seconds; index by attempt, capped at the last
_DEXES = ("", "xyz", "mkts")   # "" = main (crypto); others = stock/commodity/index perp dexes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("price_collector")


async def _ping_forever(ws) -> None:
    """HL closes idle sockets; keep it alive with an app-level ping (protocol pongs alone aren't enough)."""
    while True:
        await asyncio.sleep(_PING_SECS)
        await ws.send(json.dumps({"method": "ping"}))


async def _run_once(store) -> None:
    async with websockets.connect(HL_WS_URL, open_timeout=15, close_timeout=5) as ws:
        for dex in _DEXES:
            sub = {"type": "allMids"} if not dex else {"type": "allMids", "dex": dex}
            await ws.send(json.dumps({"method": "subscribe", "subscription": sub}))
        log.info("connected + subscribed to allMids on: main,%s", ",".join(d for d in _DEXES if d))
        pinger = asyncio.create_task(_ping_forever(ws))
        merged: dict[str, str] = {}   # accumulate mids across all dexes (disjoint key namespaces)
        try:
            n = 0
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("channel") != "allMids":
                    continue
                mids = msg.get("data", {}).get("mids", {})
                if not mids:
                    continue
                merged.update(mids)
                store.set_mids(merged, time.time())
                n += 1
                if n == 1 or n % 40 == 0:   # heartbeat log, not every tick
                    log.info("stored %d mids (update #%d) BTC=%s xyz:AAPL=%s mkts:US500=%s",
                             len(merged), n, merged.get("BTC"), merged.get("xyz:AAPL"), merged.get("mkts:US500"))
        finally:
            pinger.cancel()


async def main() -> None:
    store = make_store()
    log.info("price collector starting, store=%s", type(store).__name__)
    attempt = 0
    while True:
        try:
            await _run_once(store)
            attempt = 0   # the read loop exited cleanly (rare) — reset backoff before reconnecting
        except Exception as e:   # noqa: BLE001 — a collector must never die; log and reconnect
            delay = _RECONNECT_BACKOFF[min(attempt, len(_RECONNECT_BACKOFF) - 1)]
            # "warning" not "error" -- a single reconnect is routine (HL closes idle sockets); logged
            # centrally anyway since a SPIKE in frequency, or a sustained outage, is a real signal the
            # whole app depends on (every wallet's live-marked value comes from this feed).
            error_log.log(f"price feed ws error: {e}; reconnecting in {delay}s",
                         service="price-collector", severity="warning", category="network",
                         event="price_ws_reconnect", detail={"attempt": attempt})
            log.warning("ws error (%s); reconnecting in %ss", e, delay)
            await asyncio.sleep(delay)
            attempt += 1


if __name__ == "__main__":
    asyncio.run(main())
