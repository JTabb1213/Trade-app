"""queries.py — read-side of the sql service: computed stats and the trade blotter, built off the
tables ingest.py fills in. Routes call these; they never touch sqlite directly."""
from __future__ import annotations

import json
from datetime import datetime

from app.core.config import account_symbols
from app.services.sql.db import get_conn


def account_stats(account: str) -> dict:
    """Win rate / profit factor / net PnL from HL's own closed fills -- ground truth, independent of
    whatever the bot's own logs claim happened. Scoped to the account's actual configured coin
    universe (account_symbols) so a manual trade or leftover pre-deploy test fill (different coin,
    same account) doesn't get counted as a strategy result -- see n_excluded_outside_universe."""
    allowed = account_symbols(account)
    conn = get_conn()

    where = "account = ? AND dir LIKE 'Close%'"
    params: list = [account]
    if allowed:
        placeholders = ",".join("?" * len(allowed))
        where += f" AND bare_coin IN ({placeholders})"
        params += list(allowed)

    row = conn.execute(
        f"""SELECT
             COUNT(*) AS n_closes,
             SUM(CASE WHEN closed_pnl > 0 THEN 1 ELSE 0 END) AS n_wins,
             SUM(CASE WHEN closed_pnl > 0 THEN closed_pnl ELSE 0 END) AS gross_win,
             SUM(CASE WHEN closed_pnl < 0 THEN -closed_pnl ELSE 0 END) AS gross_loss,
             SUM(closed_pnl) AS net_pnl,
             SUM(fee) AS total_fees
           FROM hl_fills WHERE {where}""",
        params,
    ).fetchone()

    n_excluded = 0
    if allowed:
        placeholders = ",".join("?" * len(allowed))
        excl = conn.execute(
            f"SELECT COUNT(*) AS n FROM hl_fills WHERE account = ? AND dir LIKE 'Close%' "
            f"AND bare_coin NOT IN ({placeholders})",
            [account, *allowed],
        ).fetchone()
        n_excluded = excl["n"]
    conn.close()

    n_closes = row["n_closes"] or 0
    n_wins = row["n_wins"] or 0
    gross_win = row["gross_win"] or 0.0
    gross_loss = row["gross_loss"] or 0.0
    return {
        "account": account,
        "n_closes": n_closes,
        "win_rate": (n_wins / n_closes) if n_closes else None,
        "profit_factor": (gross_win / gross_loss) if gross_loss else None,
        "net_pnl": round(row["net_pnl"] or 0.0, 6),
        "total_fees": round(row["total_fees"] or 0.0, 6),
        "n_excluded_outside_universe": n_excluded,
    }


def recent_fills(account: str, limit: int = 100) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM hl_fills WHERE account = ? ORDER BY time_ms DESC LIMIT ?",
        (account, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def recent_bot_events(strategy: str, limit: int = 100) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, strategy, symbol, event, ts, raw FROM bot_events WHERE strategy = ? "
        "ORDER BY id DESC LIMIT ?",
        (strategy, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _parse_ts_ms(ts: str) -> int | None:
    if not ts:
        return None
    try:
        return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def reconcile(account: str, tolerance_secs: int = 300) -> dict:
    """Diffs hl_fills against bot_events for one account (registry keys name both the same way).
    Matching is heuristic -- symbol + a time window -- since there's no shared ID between HL's fills
    and the bot's own log. A bot_event with dry=true is EXPECTED to have no HL fill (paper trade),
    so it's excluded from the flagged list rather than reported as a mismatch.

    unmatched_events = bot said it traded for real, but no HL fill shows up -- a failed order that
                       got logged as if it succeeded, or a bug in the logging itself.
    unmatched_fills  = HL executed something the bot never logged -- most likely a manual trade
                       placed outside the bot, or (rarer) the bot crashed between filling and logging.
    """
    conn = get_conn()
    fills = [dict(r) for r in conn.execute(
        "SELECT * FROM hl_fills WHERE account = ? ORDER BY time_ms", (account,)
    ).fetchall()]
    events = [dict(r) for r in conn.execute(
        "SELECT * FROM bot_events WHERE strategy = ? ORDER BY ts", (account,)
    ).fetchall()]
    conn.close()

    tol_ms = tolerance_secs * 1000
    matched_tids: set[int] = set()
    unmatched_events = []

    for ev in events:
        ev_ms = _parse_ts_ms(ev["ts"])
        raw = json.loads(ev["raw"])
        is_dry = bool(raw.get("dry"))
        match = None
        if ev_ms is not None:
            for f in fills:
                if f["tid"] in matched_tids:
                    continue
                if f["bare_coin"] == ev["symbol"] and abs(f["time_ms"] - ev_ms) <= tol_ms:
                    match = f
                    break
        if match:
            matched_tids.add(match["tid"])
        elif not is_dry:
            unmatched_events.append(ev)

    unmatched_fills = [f for f in fills if f["tid"] not in matched_tids]

    return {
        "account": account,
        "n_fills": len(fills),
        "n_events": len(events),
        "n_matched": len(matched_tids),
        "unmatched_events": unmatched_events,
        "unmatched_fills": unmatched_fills,
    }
