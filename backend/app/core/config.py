"""
config.py — backend settings: external URLs + the registry of accounts this dashboard knows about.

Read-only by design: this backend never imports or touches HL_API_WALLET_KEY (the signing key), only
HL_ACCOUNT_ADDRESS (public, not a secret). It resolves each account's address straight out of the
strategy's own .env under live_strategies/ -- that .env stays the single source of truth; nothing is
duplicated here.

URLs are overridable via backend/.env (see .env.example) so e.g. swapping to HL's testnet is a config
edit, not a code edit. Same tiny hand-rolled loader the live_strategies bots use, for consistency.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]          # .../aa/app/backend
APP_ROOT = BACKEND_ROOT.parent                                # .../aa/app
REPO_ROOT = APP_ROOT.parent                                   # .../aa (backend now nests under app/)
LIVE_STRATEGIES = REPO_ROOT / "live_strategies"
HL_PARAMS_FILE = LIVE_STRATEGIES / "hl_shared" / "hl_params.json"


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


_load_env(BACKEND_ROOT / ".env")

# ---- external URLs (add more here as more venues/services are integrated) ----
HL_API = os.environ.get("HL_API", "https://api.hyperliquid.xyz")

# Public Arbitrum RPC + the canonical USDC contract, for the "on-chain (non-HL) balance" of a wallet
# -- the USDC sitting in the wallet itself, before it's deposited to Hyperliquid. Same values the
# bridge_relay already uses (relayer/config.example.json); a keyless read (eth_call balanceOf), no
# secret. Overridable via backend/.env if a private RPC is ever preferred.
ARBITRUM_RPC = os.environ.get("ARBITRUM_RPC", "https://arb1.arbitrum.io/rpc")
ARBITRUM_USDC = os.environ.get("ARBITRUM_USDC", "0xaf88d065e77c8cC2239327C5EDb3A432268e5831")

# ---- Deposit on-ramp (bridge_relay): gasless Arbitrum USDC -> Hyperliquid ----
# The one WRITE path that touches a fund-moving key. The wallet's OWNER key only signs free EIP-2612
# permits (transient, never stored); the RELAYER key below pays every gas fee + skims a flat USDC fee,
# so funding wallets never need ETH. This is higher-stakes than the read paths, so it's OPT-IN: if
# RELAYER_PRIVATE_KEY is unset the /deposit route answers 503 and nothing else is affected. The relayer
# key is a gas-payer only -- it can't move user funds (a bridge needs the user's own permit) and can't
# sweep the contract (owner-only) -- but it's still a real key, so it lives ONLY in the process env, never
# in the DB or code. The bridge_relay package (its audited contract-interaction code) is imported lazily
# by services/onramp/hl_deposit.py from BRIDGE_RELAY_DIR; BRIDGE_RELAY_CONFIG is public (no keys).
RELAYER_PRIVATE_KEY = os.environ.get("RELAYER_PRIVATE_KEY")
BRIDGE_RELAY_DIR = APP_ROOT / "bridge_relay"
BRIDGE_RELAY_CONFIG = BRIDGE_RELAY_DIR / "relayer" / "config.json"

# Flat USDC skim on a gasless Send (services/onramp/hl_send.py). The relayer pays a couple cents of
# Arbitrum gas per send; this small fee is routed to the bridge contract (alongside deposit skims) so its
# rebalance() keeps the relayer's ETH float topped up. Kept much smaller than the ~$1 deposit skim because a
# plain on-chain transfer is far cheaper than a bridge. Env-tunable without a redeploy.
SEND_FEE_USD = float(os.environ.get("SEND_FEE_USD", "0.10"))

# Relayer OPS (routes/relayer.py + relayer_monitor.py): a SEPARATE operator-only surface to watch the bridge
# contract's reserves and manually swap accumulated USDC skims -> ETH (rebalance). Gated by a shared admin
# token (operator-only, distinct from user sessions); ops are DISABLED (503) if it's unset. The low-reserve
# Telegram alert reads its bot/chat from env too. All in backend/.env, never in code/DB.
RELAYER_ADMIN_TOKEN = os.environ.get("RELAYER_ADMIN_TOKEN")
RELAYER_ALERT_BOT_TOKEN = os.environ.get("RELAYER_ALERT_BOT_TOKEN")
RELAYER_ALERT_CHAT_ID = os.environ.get("RELAYER_ALERT_CHAT_ID")
# Alert when the contract's ETH reserve covers fewer than this many more bridges (topUpWei each).
RELAYER_LOW_RUNWAY_DEPOSITS = int(os.environ.get("RELAYER_LOW_RUNWAY_DEPOSITS", "40"))

# routes/webhooks.py: Alchemy's Address Activity webhook (instant on-chain balance refresh instead of
# waiting on the collector's poll). The signing key Alchemy shows when you create the webhook -- used to
# verify each payload's HMAC-SHA256 signature, NOT a fund-custody secret. Disabled (503) while unset, same
# "off until configured" default as RELAYER_ADMIN_TOKEN.
ALCHEMY_WEBHOOK_SIGNING_KEY = os.environ.get("ALCHEMY_WEBHOOK_SIGNING_KEY")

# services/onramp/alchemy_notify.py: auto-syncs the webhook's watch list as wallets are added/removed.
# ALCHEMY_NOTIFY_AUTH_TOKEN is a THIRD, separate Alchemy credential (account-level, can modify webhook
# config) -- distinct from the RPC key and the signing key above. ALCHEMY_WEBHOOK_ID identifies which
# webhook to update. Unset either -> auto-sync silently no-ops (addresses stay manually managed).
ALCHEMY_NOTIFY_AUTH_TOKEN = os.environ.get("ALCHEMY_NOTIFY_AUTH_TOKEN")
ALCHEMY_WEBHOOK_ID = os.environ.get("ALCHEMY_WEBHOOK_ID")

# HL perp collateral can live on the main dex OR the "xyz" stock-perp builder dex (gap/earnings/
# opening_momentum trade xyz; the dip bots trade main). A wallet's true perp balance is the sum of
# accountValue across every dex it might hold on, so the balance reader queries all of these. "" =
# main dex (no `dex` field in the info request).
HL_PERP_DEXES: list[str] = ["", "xyz"]

# ---- strategy performance modelling ----
# Standardized round-trip cost (%) subtracted from each trade's GROSS return on the Strategies tab,
# so every strategy is compared on one assumed fee+slippage basis rather than its real, varying fills.
# Default blends the dip backtests' 0.08%/round-trip fee with a few bps of slippage; tunable per
# request via ?cost_pct= and overridable here. This is the "assumed fees/slippage" knob.
ASSUMED_COST_PCT = float(os.environ.get("ASSUMED_COST_PCT", "0.10"))

# name -> path to the strategy's .env (HL_ACCOUNT_ADDRESS is read out of it on demand; the file's
# HL_API_WALLET_KEY line is never read). Add a line here for each bot the dashboard should track.
ACCOUNTS: dict[str, Path] = {
    "hl_long_dip": LIVE_STRATEGIES / "hl_long_dip" / ".env",
    "hl_short_dip": LIVE_STRATEGIES / "hl_short_dip" / ".env",
    "hl_gap": LIVE_STRATEGIES / "hl_gap" / ".env",
    "hl_earnings": LIVE_STRATEGIES / "hl_earnings" / ".env",
}

# HL builder dex each account's margin actually lives on (None = main dex). Mirrors each bot's own
# HL_DEX wiring: hl_long_dip/hl_short_dip trade the main dex directly; hl_gap/hl_earnings trade the
# "xyz" stock-perp builder dex, so querying the main dex for them returns an empty/zero state even
# though real money sits there (plus, per those bots' own pre-trade check, some sits in spot -- see
# get_account_state in the hyperliquid service, which adds both together).
ACCOUNT_DEX: dict[str, str | None] = {
    "hl_long_dip": None,
    "hl_short_dip": None,
    "hl_gap": "xyz",
    "hl_earnings": "xyz",
}

# ---- newer app/bots/ clones (StrategyLog format) ----
# Distinct keys from the hl_* ones above -- these are the app/bots/ dogfood clones (paper twins +
# one small real test account each), a DIFFERENT process from the older, longer-running live_strategies
# production bots those hl_* keys track. Both can be ingested side by side; nothing here replaces the
# hl_* entries. Each clone's detector writes ONE ROW PER COMPLETED TRADE already (entry_time/exit_time/
# entry_price/exit_price/exit_reason/gross_pct/fee_pct/net_pct) -- schema-normalized for by
# ingest.ingest_bot_events / strategy_metrics._extract_trade, see those files for the field mapping.
BOTS_ROOT = APP_ROOT / "bots"
STRATEGY_TRADE_LOGS: dict[str, Path] = {
    "short_dip": BOTS_ROOT / "short_dip_live" / "detector" / "history" / "expected_trades.jsonl",
    "gap": BOTS_ROOT / "gap_live" / "detector" / "history" / "expected_trades.jsonl",
    "long_dip": BOTS_ROOT / "long_dip_live" / "detector" / "history" / "expected_trades.jsonl",
    "earnings": BOTS_ROOT / "earnings_live" / "detector" / "history" / "expected_trades.jsonl",
    "opening_momentum": BOTS_ROOT / "opening_momentum_live" / "detector" / "history" / "expected_trades.jsonl",
}

# the live bots' OWN accounts database (app/db/accounts.db, schema.sql) -- the ground truth for who is
# subscribed to what. Read-only here, and only ever COUNTED (never decrypts a key), to answer "how many
# live accounts are trading strategy X right now". Distinct from accounts_v2.db (the dashboard's own
# login/wallets subsystem below) and from analytics.db (the ingested read-side store). The `strategy`
# values in its subscriptions table match the STRATEGY_TRADE_LOGS keys above (gap/earnings/long_dip/short_dip).
ACCOUNTS_DB_PATH = APP_ROOT / "db" / "accounts.db"


# ---- self-service accounts/wallets (login + user-added wallets) ----
# Separate database from the SQL-ingest analytics store (services/sql/db.py -> analytics.db) AND from
# the live bots' own app/db/accounts.db (schema.sql) -- see app/db/ACCOUNTS_DESIGN.md. This is a new,
# from-scratch subsystem: a human logs in, adds a wallet by address, sees its live balance.
ACCOUNTS_V2_DB_PATH = APP_ROOT / "db" / "accounts_v2.db"
ACCOUNTS_V2_SCHEMA_PATH = APP_ROOT / "db" / "accounts_v2_schema.sql"

# OHLCV candlestick store (services/candles/) — historical chart data, backfilled from Binance (crypto) /
# Databento (stocks) and extended forward from HL. Independent SQLite so a user's chart reads a fast local
# DB, never HL per-request. Overridable via CANDLE_DB env (e.g. a scratch path for local backfill tests).
CANDLES_DB_PATH = os.environ.get("CANDLE_DB") or str(APP_ROOT / "db" / "candles.db")
CANDLES_SCHEMA_PATH = APP_ROOT / "db" / "candles_schema.sql"

# Portfolio-value snapshot store (services/portfolio/) — the local mirror powering the Robinhood-style
# account chart, written by the aa-portfolio-collector service. Its OWN SQLite (like candles.db) so the
# collector is the sole writer of this file and never contends with the backend on accounts_v2.db; the
# dashboard reads it locally, never HL per request. Overridable via PORTFOLIO_DB env for local tests.
PORTFOLIO_DB_PATH = os.environ.get("PORTFOLIO_DB") or str(APP_ROOT / "db" / "portfolio.db")
PORTFOLIO_SCHEMA_PATH = APP_ROOT / "db" / "portfolio_schema.sql"

# app/core/error_log.py — the central structured error journal (JSONL), shared across every backend
# process (both web instances + the standalone collectors). On by default, no opt-in needed (pure
# logging, no external credential). Overridable via ERROR_LOG_PATH env for local tests.
ERROR_LOG_PATH = os.environ.get("ERROR_LOG_PATH") or str(APP_ROOT / "db" / "errors.jsonl")

# Fernet master key for encrypting TRADE credentials (HL agent keys) stored in accounts_v2.db
# (wallet.trade_credentials_encrypted). Same convention as app/db/add_account.py + the schema's
# *_encrypted columns; it lives in backend/.env, never in the DB. REQUIRED once the agent-key trading
# feature is used -- the earlier address-only read slice deliberately had no such dependency (see
# services/identity/wallets.py header). Generate once:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
ACCOUNTS_DB_MASTER_KEY = os.environ.get("ACCOUNTS_DB_MASTER_KEY")


def read_env_value(env_path: Path, key: str) -> str | None:
    """Pull a single KEY=value line out of a strategy's .env -- targeted, so this never has to read
    (or risk exposing) anything else in the file, e.g. HL_API_WALLET_KEY."""
    if not env_path.exists():
        return None
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def account_symbols(account: str) -> set[str]:
    """The bare tickers (no dex prefix) this account's own strategy is actually configured to trade
    -- used to filter fills that came from something other than the strategy itself (manual trades,
    the pre-deploy HL mechanics test, etc.) out of the performance stats. Empty set = unknown
    universe, caller should not filter."""
    if account in ("hl_long_dip", "hl_short_dip"):
        raw = read_env_value(ACCOUNTS[account], "SYMBOLS") or ""
        return {s.strip().upper() for s in raw.split(",") if s.strip()}
    if account in ("hl_gap", "hl_earnings") and HL_PARAMS_FILE.exists():
        params = json.loads(HL_PARAMS_FILE.read_text())
        key = "gap_symbols" if account == "hl_gap" else "earnings_symbols"
        return {s.upper() for s in params.get(key, [])}
    return set()
