# Trade-app

A full-stack trading dashboard for Hyperliquid perpetuals, with zero-knowledge authentication and gasless
on-chain settlement. Built as a personal project; this repo is an excerpt of the application layer
(frontend + backend) from a larger private system — the trading-bot fleet, deployment tooling, and live
databases are not included.

## What it does

- **Trade & track positions** on Hyperliquid perpetuals, with live prices, portfolio valuation, and trade
  history.
- **Zero-knowledge auth**: your password is never sent to the server. The browser derives a vault key
  (encrypts your keys locally) and a separate auth hash (proves your identity) from one master password —
  the server only ever sees the auth hash, and a database leak reveals neither your password nor your keys.
- **Gasless on-chain money movement**: deposit, withdraw, and send USDC without holding ETH for gas, via
  EIP-2612 permits and EIP-3009 `transferWithAuthorization` meta-transactions relayed through a custom
  Arbitrum smart contract.
- **A three-tier data pipeline**: background collectors are the only processes that ever call Hyperliquid
  or an RPC node; every user-facing read comes from a local cache (Redis for live prices, SQLite for
  candles/portfolio history), marked against the live feed at zero exchange cost per request.

## Stack

- **Backend**: Python, FastAPI, SQLite
- **Frontend**: React, TypeScript, Vite
- **Auth/crypto**: WebCrypto (AES-GCM, PBKDF2), `eth_account`, EIP-712 signing
- **Chain**: Hyperliquid (perps + spot), Arbitrum (USDC settlement)

## Structure

```
backend/    FastAPI app — routes, services (identity/auth, Hyperliquid client, on-ramp/relay, portfolio,
            candles, live prices), SQLite schema
frontend/   React + TypeScript SPA — trading UI, portfolio views, the client-side keystore/signing layer
```

## Running locally

Both folders ship a `.env.example` — copy to `.env` and fill in the values you need (most features degrade
gracefully without them; see the comments in `backend/.env.example`). This excerpt doesn't include the
database schema files or the trading-bot processes some optional features integrate with, so a subset of
routes won't have live data to show without those.

```bash
# backend
cd backend && pip install -r requirements.txt
uvicorn app.server:app --reload --port 8000

# frontend
cd frontend && npm install && npm run dev
```
