"""
ingest.py — pulls from the two sources of truth into SQLite:
  - HL fills (ground truth for money: real fill price, fee, closedPnl) via the hyperliquid service.
  - each strategy's trades.jsonl (ground truth for intent: what the bot meant to do, and why).

Full-reload per source on every call: at these volumes (hundreds of rows) that's simpler and safer
than tracking incremental file offsets, and it's self-correcting if a row was ever malformed. hl_fills
uses INSERT OR IGNORE keyed on HL's own tid, so it accumulates across calls even though user_fills()
only returns HL's most recent ~2000 -- older rows already ingested aren't touched.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.core.config import ACCOUNTS, LIVE_STRATEGIES, STRATEGY_TRADE_LOGS
from app.services.sql.db import get_conn


def _bare_coin(coin: str) -> str:
    """Strips a builder-dex prefix ("xyz:NVDA" -> "NVDA") so stock-perp fills compare against the
    bare ticker the bot itself trades. Main-dex coins ("BTC") have no ":" and pass through unchanged."""
    return coin.rsplit(":", 1)[-1]


def ingest_hl_fills(account: str) -> int:
    # LAZY import: the HL/wallet domain (hl_service -> hl_client, the live_strategies wiring) is only
    # needed for real-fill ingest. Importing it here rather than at module top keeps the strategy-log
    # ingest path (ingest_bot_events / ingest_all_events) free of that dependency, so the Strategies-
    # only backend boots without the wallet domain wired up yet (see server.py's step-one note).
    from app.services.hyperliquid import service as hl_service
    fills = hl_service.get_fills(account)
    conn = get_conn()
    with conn:
        for f in fills:
            conn.execute(
                """INSERT OR IGNORE INTO hl_fills
                   (tid, account, coin, bare_coin, side, px, sz, time_ms, fee, fee_token, closed_pnl,
                    dir, oid, hash)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (f["tid"], account, f["coin"], _bare_coin(f["coin"]), f["side"], float(f["px"]),
                 float(f["sz"]), f["time"], float(f["fee"]), f.get("feeToken"), float(f["closedPnl"]),
                 f.get("dir"), f.get("oid"), f.get("hash")),
            )
    conn.close()
    return len(fills)


def ingest_bot_events(strategy: str, log_path: Path | None = None) -> int:
    """log_path override exists for tests -- production always reads the strategy's own trades.jsonl."""
    log_path = log_path or (LIVE_STRATEGIES / strategy / "trades.jsonl")
    if not log_path.exists():
        return 0
    rows = []
    for line in log_path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue   # tolerate a torn last line if ingest ever races a write
    conn = get_conn()
    with conn:
        conn.execute("DELETE FROM bot_events WHERE strategy = ?", (strategy,))
        for r in rows:
            # dip bots log "symbol"; stock bots log "ticker" -- normalize to one column
            symbol = r.get("symbol") or r.get("ticker")
            # older live_strategies schemas log a bare "ts" + "event" per logged EVENT (ENTER/EXIT
            # as separate rows); the newer app/bots/ StrategyLog logs ONE row per COMPLETED TRADE,
            # timestamped/labeled at exit instead ("exit_time"/"exit_reason") -- normalize to the
            # same two columns so ORDER BY ts and the reason column work identically either way.
            ts = r.get("ts") or r.get("exit_time")
            event = r.get("event") or r.get("exit_reason")
            conn.execute(
                "INSERT INTO bot_events (strategy, symbol, event, ts, raw) VALUES (?,?,?,?,?)",
                (strategy, symbol, event, ts, json.dumps(r)),
            )
    conn.close()
    return len(rows)


def ingest_all_fills() -> dict:
    """Real wallet fills only -- what POST /portfolio/refresh triggers."""
    return {f"{name}_fills": ingest_hl_fills(name) for name in ACCOUNTS}


def ingest_all_events() -> dict:
    """Strategy trade logs only, both schemas -- what POST /strategies/refresh triggers."""
    result = {f"{name}_events": ingest_bot_events(name) for name in ACCOUNTS}
    for name, log_path in STRATEGY_TRADE_LOGS.items():
        result[f"{name}_events"] = ingest_bot_events(name, log_path=log_path)
    return result


def ingest_all() -> dict:
    """Both domains at once -- kept for convenience (e.g. a single ops cron hitting one function),
    but the two routes below call the domain-specific halves above, not this."""
    return {**ingest_all_fills(), **ingest_all_events()}
