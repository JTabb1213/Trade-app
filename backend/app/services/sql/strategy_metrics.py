"""
strategy_metrics.py — turns the raw bot_events log into per-strategy PERFORMANCE, the "is the edge
working" view (Strategies tab). Deliberately NOT wallet fills: it reads each bot's own exit events,
which already encode a complete round trip (entry px, exit px, realized %), with any scale-in ladder
already averaged into one number by the bot. So there's no fill-pairing here -- one exit event = one
trade.

A "completed trade" is any bot_event whose logged payload carries a realized-return field. That's
schema-driven (not a hardcoded list of exit-reason names) so it survives new reasons and works across
all three schemas at once:
  - dip bots     -> "gross_pnl_pct"
  - gap/earnings -> "pnl_pct"
An ENTER/OPEN/ADD event has no such field, so it's naturally skipped.

Returns are modelled on ONE standardized cost basis (config.ASSUMED_COST_PCT, overridable per call)
so strategies compare apples-to-apples: net_pct = gross_pct - assumed_cost. Because the bots trade
fixed NOTIONAL per trade (not fixed fraction of bankroll), the equity curve SUMS the per-trade
percentages rather than compounding them -- summing is the faithful model for fixed-notional sizing.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.core.config import ASSUMED_COST_PCT
from app.core.strategies import strategy_blurb
from app.services.sql.db import get_conn

# dashboard-facing window labels -> lookback timedelta. "all" (or an unrecognized label) means no
# filter at all -- since inception. Kept as a plain dict (not an enum) so a route can validate
# against WINDOWS.keys() without importing anything beyond this module.
WINDOWS: dict[str, timedelta | None] = {
    "week": timedelta(days=7),
    "month": timedelta(days=30),
    "all": None,
}


def _parse_ts(ts: str | None) -> datetime | None:
    """Both schemas' timestamps are ISO 8601, just with different suffixes ('Z' vs '+00:00') --
    normalize before parsing so string-level differences never affect the comparison below."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def window_cutoff(window: str) -> datetime | None:
    """None means no cutoff (the 'all'/since-inception case, or an unrecognized label)."""
    delta = WINDOWS.get(window)
    return (datetime.now(timezone.utc) - delta) if delta else None


def _since_cutoff(since: str | None) -> datetime | None:
    """Absolute cutoff from a ?since= value (a plain date 'YYYY-MM-DD' or a full ISO datetime). This is
    what makes a card read as "only the CURRENT config" -- e.g. since the 07-21 up-gap-off/systemd
    change -- instead of blended dead-config history. A date-only or otherwise tz-naive value is
    assumed UTC so it can be compared against the (tz-aware) trade timestamps; an unparseable/empty
    value means no cutoff. Reuses _parse_ts so 'Z' vs '+00:00' and date-only all normalize the same."""
    if not since:
        return None
    dt = _parse_ts(since)
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

# fields that mean "this event closed a trade, here's its gross % return" -- first match wins.
# gross_pct is the newer app/bots/ StrategyLog schema (one row per completed trade already, unlike
# the other two which are the exit-event field name in the older live_strategies event-pair logs).
_GROSS_PCT_KEYS = ("gross_pnl_pct", "pnl_pct", "gross_pct")


def _extract_trade(raw: dict) -> dict | None:
    """A completed round trip, normalized across schemas -- or None if this event isn't an exit."""
    matched_key = next((k for k in _GROSS_PCT_KEYS if raw.get(k) is not None), None)
    if matched_key is None:
        return None
    gross = float(raw[matched_key])
    if matched_key == "gross_pct":
        # UNIT MISMATCH, not a typo: the newer app/bots/ StrategyLog stores this as a 0-1 FRACTION
        # (0.023523 == 2.3523%), verified against a real logged trade. The older live_strategies
        # schemas' gross_pnl_pct/pnl_pct are already percentage POINTS (e.g. gap_pct: -2.526 means
        # -2.526%, confirmed against that bot's own logged output) -- the same units ASSUMED_COST_PCT
        # is denominated in (config.py: "0.10" means 0.10%, not 10%). Silently subtracting a
        # percentage-point cost from a fraction would be off by 100x, so normalize to percentage
        # points here, once, rather than let every downstream consumer guess the unit.
        gross *= 100
    return {
        "symbol": raw.get("symbol") or raw.get("ticker"),
        "gross_pct": gross,
        # older schemas stamp "ts"/"event" per logged event; the newer app/bots/ StrategyLog stamps
        # "exit_time"/"exit_reason" on its one-row-per-completed-trade entries -- see ingest.py's
        # matching normalization for why these two names cover every schema in use.
        "ts": raw.get("ts") or raw.get("exit_time"),
        "reason": raw.get("event") or raw.get("exit_reason"),
        # entry_time/entry_price/exit_price/side only exist on the newer app/bots/ StrategyLog schema
        # (one row per completed trade) -- None on the older per-event schemas, which the Strategies
        # tab doesn't read anyway (_STRATEGIES = STRATEGY_TRADE_LOGS keys only). Carried through so the
        # per-trade transactions table can show them without any extra read (still pure sqlite/JSONL,
        # no HL call -- this is the detector's OWN logged fill, not a real HL fill).
        "side": raw.get("side"),
        "entry_time": raw.get("entry_time"),
        "entry_price": raw.get("entry_price"),
        "exit_price": raw.get("exit_price"),
    }


def _round_trips(strategy: str, cost_pct: float) -> list[dict]:
    """All completed trades for a strategy, oldest-first, each with net_pct after the assumed cost."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT raw FROM bot_events WHERE strategy = ? ORDER BY ts", (strategy,)
    ).fetchall()
    conn.close()

    trips = []
    for r in rows:
        trade = _extract_trade(json.loads(r["raw"]))
        if trade is None:
            continue
        trade["net_pct"] = round(trade["gross_pct"] - cost_pct, 4)
        trips.append(trade)
    return trips


def _drawdown(equity_curve: list[float]) -> float:
    """Max peak-to-trough drop on the (additive, fixed-notional) cumulative curve, in % points."""
    peak = 0.0
    max_dd = 0.0
    for cum in equity_curve:
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    return round(max_dd, 4)


def strategy_metrics(strategy: str, cost_pct: float | None = None, window: str = "all",
                     since: str | None = None) -> dict:
    cost = ASSUMED_COST_PCT if cost_pct is None else cost_pct
    all_trips = _round_trips(strategy, cost)  # unfiltered -- needed for active_since below
    meta = strategy_blurb(strategy)

    # active_since always reflects the strategy's TRUE first-ever trade, independent of whatever
    # window/since is being viewed -- "when did this go live" shouldn't change depending on whether
    # you're looking at last week's numbers or all-time's.
    active_since = all_trips[0]["ts"] if all_trips else None

    # effective cutoff = the MORE RECENT (most restrictive) of the relative window and the absolute
    # `since` date, so the two compose sanely when both are supplied. Either being None just drops out.
    cutoffs = [c for c in (window_cutoff(window), _since_cutoff(since)) if c is not None]
    cutoff = max(cutoffs) if cutoffs else None
    trips = all_trips if cutoff is None else [
        t for t in all_trips if (ts := _parse_ts(t["ts"])) is not None and ts >= cutoff
    ]

    base = {
        "strategy": strategy,
        "label": meta["label"],
        "direction": meta["direction"],
        "blurb": meta["blurb"],
        "assumed_cost_pct": cost,
        "window": window,
        "since": since,   # echo back the applied cutoff so the UI can show what it's filtering on
        "n_trades": len(trips),
        "active_since": active_since,
    }
    if not trips:
        return {**base, "win_rate": None, "profit_factor": None, "avg_net_pct": None,
                "total_net_pct": None, "total_gross_pct": None, "max_drawdown_pct": None,
                "calmar": None, "equity_curve": []}

    nets = [t["net_pct"] for t in trips]
    wins = [n for n in nets if n > 0]
    losses = [n for n in nets if n < 0]
    gross_win = sum(wins)
    gross_loss = -sum(losses)   # positive magnitude

    cum = 0.0
    equity_curve = []
    for t in trips:
        cum = round(cum + t["net_pct"], 4)
        equity_curve.append({
            "ts": t["ts"], "symbol": t["symbol"], "net_pct": t["net_pct"], "cum_pct": cum,
            "side": t["side"], "entry_time": t["entry_time"], "entry_price": t["entry_price"],
            "exit_price": t["exit_price"], "gross_pct": t["gross_pct"], "reason": t["reason"],
        })

    total_net = round(sum(nets), 4)
    max_dd = _drawdown([p["cum_pct"] for p in equity_curve])

    return {
        **base,
        "win_rate": round(len(wins) / len(nets), 4),
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss else None,
        "avg_net_pct": round(total_net / len(nets), 4),
        "total_net_pct": total_net,
        "total_gross_pct": round(sum(t["gross_pct"] for t in trips), 4),
        "max_drawdown_pct": max_dd,
        "calmar": round(total_net / max_dd, 2) if max_dd else None,
        "equity_curve": equity_curve,
    }


def all_strategy_metrics(
    strategies: list[str], cost_pct: float | None = None, window: str = "all",
    since: str | None = None,
) -> list[dict]:
    """Summary row per strategy (equity_curve dropped -- the list view doesn't need every point)."""
    out = []
    for name in strategies:
        m = strategy_metrics(name, cost_pct, window, since)
        m.pop("equity_curve", None)
        out.append(m)
    return out
