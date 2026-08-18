"""
hl_activity.py — a wallet's real trading ACTIVITY, reconstructed from Hyperliquid's public ledger:

  1. round trips  — real fills paired open->close into whole trades, each carrying its REAL cost:
                    the entry fill fee, the exit fill fee, and the funding paid/received while the
                    position was open. This is "each transaction + total fees paid for each leg
                    (including funding)". closedPnl from HL is the GROSS realized P&L (fees/funding
                    excluded), so net_pnl = gross - entry_fee - exit_fee + funding(signed).
  2. transfers    — the NON-trade ledger: deposits, withdrawals, sends between wallets/dexes, and
                    spot<->perp moves. "All the activity not related to the strategies."

Three public keyless reads (userFills / userFunding / userNonFundingLedgerUpdates), reusing
hl_balance's POST helper. Fills are the core: if that read fails the whole thing 502s. Funding and
the ledger are best-effort -- a hiccup there still returns the trades, with a note in `errors`.

Pairing is position-tracked, not dir-string-parsed: we run a signed running size per coin (buys +,
sells -) and a trip is the span from leaving flat to returning to flat. Each fill is an ENTRY leg if
it grew |position| and an EXIT leg if it shrank it -- so laddered scale-ins (short_dip's -2/3/4/5%
rungs) fold into one trip with summed entry fees, and partial exits sum too. This handles every
schema the bots produce without depending on HL's dir text.
"""
from __future__ import annotations

import time as _time

from app.services.hl.hl_balance import HLBalanceError, _post_info

__all__ = ["get_activity", "fetch_raw", "build_activity", "HLBalanceError"]

# position considered flat below this (sizes are ~0.01-1.0; opens and closes match exactly in
# practice, so this only guards float dust).
_FLAT_EPS = 1e-8


def _bare(coin: str) -> str:
    """"xyz:BX" -> "BX"; main-dex coins ("BTC") pass through unchanged."""
    return coin.rsplit(":", 1)[-1]


def _num(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _pair_round_trips(fills: list[dict]) -> list[dict]:
    """Fills -> whole round trips, one per open->flat span, per coin. Oldest-first output."""
    by_coin: dict[str, list[dict]] = {}
    for f in fills:
        by_coin.setdefault(f.get("coin", ""), []).append(f)

    trips: list[dict] = []
    for coin, coin_fills in by_coin.items():
        coin_fills.sort(key=lambda f: f.get("time", 0))
        pos = 0.0
        trip: dict | None = None
        for f in coin_fills:
            sz = _num(f.get("sz"))
            signed = sz if f.get("side") == "B" else -sz          # B=buy(+), A=sell(-)
            fee = _num(f.get("fee"))
            px = _num(f.get("px"))
            t = int(f.get("time", 0))

            if trip is None:
                trip = {
                    "coin": _bare(coin), "coin_full": coin,
                    "direction": "long" if signed > 0 else "short",
                    "open_time": t, "close_time": None,
                    "entry_notional": 0.0, "entry_sz": 0.0, "entry_fee": 0.0,
                    "exit_notional": 0.0, "exit_sz": 0.0, "exit_fee": 0.0,
                    "gross_pnl": 0.0, "n_fills": 0,
                }

            grew = pos == 0.0 or (signed > 0) == (pos > 0)        # this fill increased |position|
            if grew:
                trip["entry_notional"] += sz * px
                trip["entry_sz"] += sz
                trip["entry_fee"] += fee
            else:
                trip["exit_notional"] += sz * px
                trip["exit_sz"] += sz
                trip["exit_fee"] += fee
            trip["gross_pnl"] += _num(f.get("closedPnl"))
            trip["n_fills"] += 1
            trip["close_time"] = t

            pos += signed
            if abs(pos) < _FLAT_EPS:                               # back to flat -> trip complete
                trips.append(_finalize(trip, closed=True))
                trip = None

        if trip is not None:                                      # position still open at end
            trip["close_time"] = None
            trips.append(_finalize(trip, closed=False))

    trips.sort(key=lambda tr: tr["open_time"], reverse=True)      # most recent first
    return trips


def _finalize(trip: dict, *, closed: bool) -> dict:
    entry_sz = trip["entry_sz"]
    exit_sz = trip["exit_sz"]
    entry_px = trip["entry_notional"] / entry_sz if entry_sz else None
    exit_px = trip["exit_notional"] / exit_sz if exit_sz else None
    return {
        "coin": trip["coin"],
        "coin_full": trip["coin_full"],
        "direction": trip["direction"],
        "status": "closed" if closed else "open",
        "open_time": trip["open_time"],
        "close_time": trip["close_time"],
        "size": round(entry_sz, 8),
        "entry_px": entry_px,
        "exit_px": exit_px,
        "gross_pnl": round(trip["gross_pnl"], 6),
        "entry_fee": round(trip["entry_fee"], 6),
        "exit_fee": round(trip["exit_fee"], 6),
        "funding": 0.0,        # filled in by _attach_funding
        "net_pnl": None,       # filled in by _attach_funding (needs funding first)
        "n_fills": trip["n_fills"],
    }


def _attach_funding(trips: list[dict], funding: list[dict]) -> None:
    """Sum each coin's funding usdc (signed: negative = you paid) over each trip's open window, then
    finalize net_pnl. Funding accrues hourly per open position; attributing by [open, close] time is
    exact when a coin holds one position at a time and flat between (these bots' behavior)."""
    by_coin: dict[str, list[tuple[int, float]]] = {}
    for ev in funding:
        d = ev.get("delta") or {}
        if d.get("type") != "funding":
            continue
        by_coin.setdefault(d.get("coin", ""), []).append((int(ev.get("time", 0)), _num(d.get("usdc"))))

    now_ms = int(_time.time() * 1000)
    for tr in trips:
        events = by_coin.get(tr["coin_full"], [])
        lo = tr["open_time"]
        hi = tr["close_time"] if tr["close_time"] is not None else now_ms
        fund = sum(usdc for (t, usdc) in events if lo <= t <= hi)
        tr["funding"] = round(fund, 6)
        tr["net_pnl"] = round(tr["gross_pnl"] - tr["entry_fee"] - tr["exit_fee"] + fund, 6)


# ledger `delta.type` -> a human label + whether the usdc amount moves money INTO (+) / OUT OF (-)
# the wallet's total, or is internal (0, e.g. spot<->perp doesn't change the wallet's net worth).
_LEDGER_LABELS: dict[str, tuple[str, int]] = {
    "deposit": ("Deposit", +1),
    "withdraw": ("Withdrawal", -1),
    "accountClassTransfer": ("Spot ↔ Perp transfer", 0),
    "internalTransfer": ("Internal transfer", 0),
    "spotTransfer": ("Spot transfer", 0),
    "subAccountTransfer": ("Sub-account transfer", 0),
    "vaultDeposit": ("Vault deposit", -1),
    "vaultWithdrawal": ("Vault withdrawal", +1),
}


def _classify_ledger(ledger: list[dict]) -> list[dict]:
    """The non-trade activity: deposits / withdrawals / transfers, newest-first. Each row has a
    signed usdc where meaningful, a human label, and a short detail string for context."""
    out: list[dict] = []
    for ev in ledger:
        d = ev.get("delta") or {}
        typ = d.get("type", "")
        label, direction = _LEDGER_LABELS.get(typ, (typ or "Activity", 0))

        # usdc amount hides under a few different keys depending on the event type
        amount = _num(d.get("usdc") if d.get("usdc") is not None else d.get("amount")
                      if d.get("amount") is not None else d.get("usdcValue"))
        detail = None
        if typ == "send":
            src, dst = d.get("sourceDex") or "spot", d.get("destinationDex") or "spot"
            same_wallet = (d.get("user", "").lower() == d.get("destination", "").lower())
            label = f"Transfer {src} → {dst}" if same_wallet else "Send"
            direction = 0 if same_wallet else -1
            detail = None if same_wallet else f"to {d.get('destination', '')[:10]}…"
        elif typ == "accountClassTransfer":
            detail = "to perp" if d.get("toPerp") else "to spot"

        out.append({
            "time": int(ev.get("time", 0)),
            "type": typ,
            "label": label,
            "usdc": round(amount * direction, 6) if direction else round(amount, 6),
            "signed": direction != 0,          # False => internal move, don't tint it as gain/loss
            "detail": detail,
        })
    out.sort(key=lambda r: r["time"], reverse=True)
    return out


def fetch_raw(address: str, since_ms: int = 0) -> dict:
    """The three raw keyless reads for one address — fills / funding / non-trade ledger — as returned by HL,
    filtered to events at/after `since_ms` (for the collector's INCREMENTAL mirror; 0 = everything). Fills
    are the core read → raises HLBalanceError if it fails; funding and ledger are fail-soft with a note in
    `errors`. Returns {fills, funding, ledger, errors?}. `build_activity` turns these into round trips —
    the split lets the collector store the raw rows locally and re-pair them offline, at zero HL cost."""
    fills = _post_info({"type": "userFills", "user": address, "startTime": since_ms}, address) or []

    errors: dict[str, str] = {}
    funding: list = []
    ledger: list = []
    try:
        funding = _post_info({"type": "userFunding", "user": address, "startTime": since_ms},
                             address) or []
    except HLBalanceError as e:
        errors["funding"] = str(e)
    try:
        ledger = _post_info(
            {"type": "userNonFundingLedgerUpdates", "user": address, "startTime": since_ms}, address
        ) or []
    except HLBalanceError as e:
        errors["transfers"] = str(e)

    out: dict = {"fills": fills, "funding": funding, "ledger": ledger}
    if errors:
        out["errors"] = errors
    return out


def build_activity(fills: list[dict], funding: list[dict], ledger: list[dict], address: str,
                   trade_limit: int | None = None) -> dict:
    """PURE reconstruction of a wallet's activity from raw HL events (no network). Pairs fills into round
    trips, attributes funding over each hold, classifies the non-trade ledger, and rolls up totals. Fed
    either by a live `fetch_raw` (the Lookup route) or by the local activity mirror (services/portfolio/
    activity.py) — identical output. Returns {address, round_trips, open_positions, transfers, totals}."""
    trips = _pair_round_trips(fills)
    _attach_funding(trips, funding)
    transfers = _classify_ledger(ledger)

    closed = [t for t in trips if t["status"] == "closed"]
    open_positions = [t for t in trips if t["status"] == "open"]
    if trade_limit:
        closed = closed[:trade_limit]

    totals = {
        "n_trades": len([t for t in trips if t["status"] == "closed"]),
        "gross_pnl": round(sum(t["gross_pnl"] for t in trips if t["status"] == "closed"), 6),
        "fees": round(sum(t["entry_fee"] + t["exit_fee"] for t in trips), 6),
        "funding": round(sum(t["funding"] for t in trips), 6),
        "net_pnl": round(sum(t["net_pnl"] for t in trips if t["status"] == "closed"
                             and t["net_pnl"] is not None), 6),
    }

    return {
        "address": address,
        "round_trips": closed,
        "open_positions": open_positions,
        "transfers": transfers,
        "totals": totals,
    }


def get_activity(address: str, trade_limit: int | None = None) -> dict:
    """Full activity for one address, read LIVE from HL. Raises HLBalanceError only if the core fills read
    fails; funding and ledger reads are fail-soft with a note in `errors`.

    Returns {round_trips, open_positions, transfers, totals, errors?}."""
    raw = fetch_raw(address)   # may raise -> 502
    result = build_activity(raw["fills"], raw["funding"], raw["ledger"], address, trade_limit)
    if raw.get("errors"):
        result["errors"] = raw["errors"]
    return result
