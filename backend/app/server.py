"""
server.py — FastAPI app entrypoint. Wires routers in; no business logic here (that's routes/ ->
services/). Read-only for the ops dashboard (hyperliquid/portfolio/strategies): never places orders,
never touches a signing key. auth/wallets/trade write to accounts_v2.db (login + user-added wallets);
`trade` additionally stores a trade-only HL AGENT key (encrypted) and places/closes real orders with
it -- that key can never withdraw/transfer (db/PASTE_KEY_FLOW.md). The owner/custody key is never stored.

Run locally:   uvicorn app.server:app --reload --port 8000
Run on the VM: same command behind an SSH tunnel (no public port) -- see backend/README.md.
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core import error_log

# MOUNTED: Strategies (per-strategy performance) + Lookup (type an address -> its subscription +
# on-chain/HL-spot/HL-perp balances; login-less, read-only, keyless -- see routes/lookup.py) + the
# login-gated self-service subsystem auth/wallets/trade (the "My Wallets" + "Trade" tabs: sign in, save
# wallets by address, view them, enable trading on one, and place/close real orders). wallets = wallet
# lifecycle (address-only); trade = trade authority + actions (stores an encrypted trade-only agent
# key, never the owner/withdraw key). STILL DEFERRED: hyperliquid/portfolio (the old ops "Wallets"
# registry) -- they import the VM-only HL client; re-add them (import + include_router) when resurfaced.
from app.routes import (
    auth, candles, deposit, funding, hl_relay, lookup, me_activity, me_portfolio, prices, relayer,
    send, settings, strategies, sub_accounts, trade, vault, wallets, webhooks,
)

app = FastAPI(title="aa dashboard backend", version="0.1.0")

# Dev-only: lets the Vite dev server (a different origin) call this API. Fine to leave permissive --
# this backend is never exposed publicly (SSH tunnel only, see server.py's own docstring).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

app.include_router(strategies.router)
app.include_router(lookup.router)
app.include_router(auth.router)
app.include_router(sub_accounts.router)   # books (groupings); wallets are filed under these
app.include_router(wallets.router)
app.include_router(trade.router)   # trade authority + actions, same /wallets/{id}/... URL space
app.include_router(deposit.router)   # Deposit (bridge_relay: Arbitrum USDC -> HL, browser-signed), same URL space
app.include_router(send.router)   # Send (gasless EIP-3009 USDC transfer to any Arbitrum address), same URL space
app.include_router(vault.router)   # cross-device sync of the browser's ENCRYPTED vault (ciphertext only)
app.include_router(hl_relay.router)   # relay browser-signed Fund/Withdraw (usdSend/withdraw3) to HL
app.include_router(prices.router)   # live HL mid prices (public), fed by the aa-price-collector service
app.include_router(funding.router)   # current hourly HL funding rates (public), cached metaAndAssetCtxs read
app.include_router(candles.router)   # historical OHLCV (public), local SQLite backfilled from Binance
app.include_router(me_portfolio.router)   # logged-in account's aggregate portfolio (hero + summed curve)
app.include_router(me_activity.router)   # logged-in account's Position + Trade history (local activity mirror)
app.include_router(settings.router)   # logged-in account's settings (today: the trading-limits order cap)
app.include_router(relayer.router)   # operator-only bridge-relay ops (reserves + manual USDC->ETH rebalance)
app.include_router(webhooks.router)   # inbound Alchemy Address Activity webhook (instant on-chain balance refresh)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """The safety net: anything not already caught by a route's own typed-exception handling lands
    here. FastAPI's own default HTTPException handling (routes/*.py's clean 400s etc.) is untouched by
    this — it only ever sees genuinely UNEXPECTED failures, which is exactly what error_log.record()
    treats as worth a full traceback. Never leaks internals to the client, same as FastAPI's own
    default 500 behavior — this only ADDS the structured server-side record that behavior lacked."""
    error_log.record(exc, event="unhandled", route=request.url.path)
    return JSONResponse(status_code=500, content={"detail": "internal server error"})
