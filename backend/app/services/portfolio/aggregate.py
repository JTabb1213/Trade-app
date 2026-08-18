"""aggregate.py — turns the per-address portfolio mirror into the logged-in ACCOUNT's view: the grand
total across every wallet it owns (hero + per-wallet bars), and the summed value curve over a range (the
Robinhood line). Reads the local snapshot mirror only — never HL — so it's a fast indexed read.

The curve sums wallets that are sampled at DIFFERENT instants by forward-filling each wallet's last-known
value onto a common bucket grid: within a range, every snapshot is floored to a bucket; each wallet carries
its most recent value forward across buckets; the total at a bucket is the sum of carried values. A wallet
only counts once it has a value (its HL seed usually pushes that back months), so the line reflects the
account's tracked total through time, not a partial sum that dips when one wallet lacks a same-instant point.
"""
from __future__ import annotations

import time

from app.services.identity import wallets as wallets_service
from app.services.portfolio import mark, pending_transfers, snapshots
from app.services.prices.store import make_store

_DAY = 86_400_000
# range -> (span_ms, bucket_ms): how far back the curve reaches, and the resampling stride. Mirrors the
# candle store's _RANGE philosophy (coarser bucket for longer spans). span_ms == 0 means "everything".
RANGES: dict[str, tuple[int, int]] = {
    "1D": (1 * _DAY, 5 * 60_000),        # ~288 pts
    "1W": (7 * _DAY, 60 * 60_000),       # ~168 pts
    "1M": (31 * _DAY, 4 * 60 * 60_000),  # ~186 pts
    "1Y": (366 * _DAY, _DAY),            # ~366 pts
    "ALL": (0, _DAY),                    # everything, daily
}


def _wallet_value(addr: str | None, holdings: dict[str, list[dict]], latest: dict[str, dict],
                  mids: dict[str, str]) -> dict:
    """Value one wallet, preferring a LIVE mark of its holdings ledger (ticks with the market, zero exchange
    calls) and falling back to the last cached value when it hasn't been reconciled yet. Returns
    {value, updated_at, breakdown, unpriced, priced} — value/breakdown are None when neither source has it."""
    rows = holdings.get(addr) if addr else None
    if rows:
        res = mark.mark_holdings(rows, mids)
        synced = max((r["synced_at"] for r in rows), default=None)
        return {"value": res["value"], "updated_at": synced, "breakdown": res["breakdown"],
                "unpriced": res["unpriced"], "priced": "live"}
    cur = latest.get(addr) if addr else None
    if cur:
        return {"value": cur["account_value"], "updated_at": cur["ts_ms"], "breakdown": None,
                "unpriced": [], "priced": "cache"}
    return {"value": None, "updated_at": None, "breakdown": None, "unpriced": [], "priced": None}


def account_overview(account_id: int) -> dict:
    """{total, updated_at, priced_through, sub_accounts:[{id, name, value, updated_at,
    wallets:[{wallet_id, label, address, value, updated_at, breakdown, unpriced}]}]}. Each wallet is marked
    LIVE from its holdings ledger against the current mids (Phase 1: server recompute on read) — so a page
    refresh reflects the market, not the last collector cycle — with a fallback to the cached value for a
    wallet the reconciler hasn't reached yet. Wallets group under their book (sub_account); each book's value
    is the sum of its wallets and the account total is the sum of books. A wallet/book with no value yet
    reports value=None and is excluded from the sums (the hero never counts a not-yet-read wallet as 0).
    Books and wallets are ordered biggest-value first. `priced_through` is 'live' if any wallet was marked
    from its ledger, else 'cache'. Each wallet also carries `pending_cash` -- USD mid-transfer on the
    Arbitrum<->HL bridge (services/portfolio/pending_transfers.py), NOT already counted in `value`/`breakdown`
    since it's absent from both sides' live balances during the window; the caller adds it in for a "total
    including what's in transit" figure."""
    wallets = wallets_service.list_wallets(account_id)
    addresses = [w["address"] for w in wallets if w.get("address")]
    holdings = snapshots.get_holdings(addresses)
    latest = snapshots.get_latest(addresses)
    mids, _ = make_store().get_mids()

    any_live = False
    groups: dict[int | None, dict] = {}
    for w in wallets:
        addr = w.get("address")
        v = _wallet_value(addr, holdings, latest, mids)
        any_live = any_live or v["priced"] == "live"
        val = v["value"]
        sid = w.get("sub_account_id")
        g = groups.get(sid)
        if g is None:
            g = groups[sid] = {"id": sid, "name": w.get("sub_account"), "value": None,
                               "updated_at": None, "wallets": []}
        g["wallets"].append({
            "wallet_id": w["id"], "label": w.get("label"), "address": addr,
            "value": val, "updated_at": v["updated_at"],
            "breakdown": v["breakdown"], "unpriced": v["unpriced"],
            "pending_cash": pending_transfers.sum_pending(addr) if addr else 0.0,
        })
        if val is not None:
            g["value"] = (g["value"] or 0.0) + val
            g["updated_at"] = max(g["updated_at"] or 0, v["updated_at"] or 0)

    total: float | None = None
    newest: int | None = None
    for g in groups.values():
        g["wallets"].sort(key=lambda x: (x["value"] is None, -(x["value"] or 0.0)))
        if g["value"] is not None:
            g["value"] = round(g["value"], 6)
            total = (total or 0.0) + g["value"]
            newest = max(newest or 0, g["updated_at"] or 0)

    sub_accounts = sorted(groups.values(), key=lambda x: (x["value"] is None, -(x["value"] or 0.0)))
    return {"total": None if total is None else round(total, 6), "updated_at": newest,
            "priced_through": "live" if any_live else "cache", "sub_accounts": sub_accounts}


def account_holdings(account_id: int) -> dict:
    """{wallets:[{wallet_id, label, address, sub_account, sub_account_id, cash, coins, perps, total,
    holdings:[line]}]} — every wallet's ledger marked LIVE per-asset against the current mids (one shared feed
    read), for the domain drill-down (Cash / Coins / Perps). The Perps domain is presented Hyperliquid-style:
    an 'Available' line (free/withdrawable = accountValue − Σ margin) plus one line per open position carrying
    its ALL-IN P&L (uPnL from the mark + realized fees/funding from the fills mirror), notional, leverage and
    margin. The cash/coins/perps TOTALS are unchanged (perps still = collateral + Σ uPnL = accountValue), so
    the domain hero matches the overview. A wallet with no ledger rows yet reports empty holdings/null totals."""
    from app.services.portfolio import activity  # local import: activity imports mark/snapshots too

    wallets = wallets_service.list_wallets(account_id)
    addresses = [w["address"] for w in wallets if w.get("address")]
    holdings = snapshots.get_holdings(addresses)
    mids, _ = make_store().get_mids()

    out: list[dict] = []
    for w in wallets:
        addr = w.get("address")
        rows = holdings.get(addr) if addr else None
        lines = mark.mark_holdings_detailed(rows, mids) if rows else []

        cash_lines = [l for l in lines if l["domain"] == "cash"]
        coin_lines = [l for l in lines if l["domain"] == "coins"]
        perp_pos = [l for l in lines if l["domain"] == "perps" and l["kind"] == "perp"]
        perp_collat = [l for l in lines if l["domain"] == "perps" and l["kind"] == "cash"]

        cash = round(sum(l["value"] for l in cash_lines if l["value"] is not None), 6)
        coins = round(sum(l["value"] for l in coin_lines if l["value"] is not None), 6)
        # perps total (unchanged): collateral + Σ uPnL == accountValue
        collat_sum = sum(l["value"] for l in perp_collat if l["value"] is not None)
        upnl_sum = sum(l.get("upnl", 0.0) for l in perp_pos)
        margin_sum = sum((l.get("margin_used") or 0.0) for l in perp_pos)
        perps = round(collat_sum + upnl_sum, 6)
        withdrawable = round(collat_sum + upnl_sum - margin_sum, 6)  # = accountValue − Σ margin

        # realized (fees/funding) per open position, to combine with the live uPnL into an all-in P&L
        realized = activity.open_realized_by_coin(addr) if addr else {}

        disp: list[dict] = list(cash_lines) + list(coin_lines)
        if perp_pos or perp_collat:
            disp.append({"domain": "perps", "kind": "cash", "asset": "USDC",
                         "location": "Available", "value": withdrawable, "priced": True})
        for l in perp_pos:
            rt = realized.get(l["asset"])
            realized_net = rt["net_pnl"] if rt and rt.get("net_pnl") is not None else 0.0
            all_in = round(l.get("upnl", 0.0) + realized_net, 6)
            cost_basis = round(abs(l.get("quantity", 0.0)) * (l.get("entry_price") or 0.0), 6)
            disp.append({
                "domain": "perps", "kind": "perp", "asset": l["asset"], "network": l["network"],
                "direction": l["direction"], "quantity": l["quantity"], "entry_price": l["entry_price"],
                "price": l["price"], "notional": l["notional"], "upnl": l["upnl"],
                "leverage": l.get("leverage"), "margin_used": l.get("margin_used"),
                "realized_pnl": round(realized_net, 6), "all_in_pnl": all_in,
                "cost_basis": cost_basis, "value": all_in, "priced": True,
            })

        out.append({
            "wallet_id": w["id"], "label": w.get("label"), "address": addr,
            "sub_account": w.get("sub_account"), "sub_account_id": w.get("sub_account_id"),
            "cash": cash, "coins": coins, "perps": perps,
            "total": round(cash + coins + perps, 6) if lines else None,
            "holdings": disp,
        })
    return {"wallets": out}


def account_history(account_id: int, rng: str) -> dict:
    """{range, interval_ms, count, points:[[ts_ms, total_value], ...]} — the summed value curve for every
    wallet the account owns, oldest→newest."""
    span_ms, bucket_ms = RANGES[rng]
    now = int(time.time() * 1000)
    since = 0 if span_ms == 0 else now - span_ms
    wallets = wallets_service.list_wallets(account_id)
    addresses = sorted({w["address"] for w in wallets if w.get("address")})
    if not addresses:
        return {"range": rng, "interval_ms": bucket_ms, "count": 0, "points": []}

    # Per wallet: last value in each bucket within the window, plus the value just before the window (the
    # left-edge forward-fill seed). A bounded range seeds from history; ALL (span 0) has no "before".
    grid: set[int] = set()
    per_addr: dict[str, dict[int, float]] = {}
    seed: dict[str, float | None] = {}
    for addr in addresses:
        bucketed: dict[int, float] = {}
        for ts_ms, val in snapshots.read_series(addr, since):
            bucketed[ts_ms - ts_ms % bucket_ms] = val   # last write wins == last value in the bucket
        per_addr[addr] = bucketed
        grid.update(bucketed)
        seed[addr] = snapshots.value_before(addr, since - 1) if span_ms else None

    if not grid:
        return {"range": rng, "interval_ms": bucket_ms, "count": 0, "points": []}

    carry: dict[str, float | None] = dict(seed)   # forward-filled running value per wallet
    points: list[list] = []
    for bt in sorted(grid):
        for addr in addresses:
            if bt in per_addr[addr]:
                carry[addr] = per_addr[addr][bt]
        vals = [v for v in carry.values() if v is not None]
        if vals:
            points.append([bt, round(sum(vals), 2)])
    return {"range": rng, "interval_ms": bucket_ms, "count": len(points), "points": points}


# Chart range -> HL portfolio window for the deposit-adjusted PnL series (HL has no year window; ALL/1Y map
# to allTime).
_PNL_WINDOW = {"1D": "day", "1W": "week", "1M": "month", "1Y": "allTime", "ALL": "allTime"}


def account_pnl(account_id: int, rng: str, scope: str = "combined") -> dict:
    """{range, window, scope, count, points:[[ts_ms, pnl], ...]} — the account's DEPOSIT-ADJUSTED PnL over
    time, summed across its wallets (pnl is additive). scope='combined' (spot+perp, the account-wide figure
    — e.g. the home hero) or 'perp' (perp dexes only — the Perps-domain chart; NOT the same number, a wallet
    with spot/cash alongside its perp book would otherwise get a mislabeled figure). Reads the local pnl
    cache (portfolio_pnl), forward-filling each wallet across the union of timestamps; no HL call on read."""
    window = _PNL_WINDOW.get(rng, "allTime")
    wallets = wallets_service.list_wallets(account_id)
    addresses = sorted({w["address"] for w in wallets if w.get("address")})
    if not addresses:
        return {"range": rng, "window": window, "scope": scope, "count": 0, "points": []}

    per_addr = {a: snapshots.read_pnl(a, window, scope) for a in addresses}
    grid = sorted({ts for series in per_addr.values() for ts, _ in series})
    if not grid:
        return {"range": rng, "window": window, "scope": scope, "count": 0, "points": []}

    idx = {a: 0 for a in addresses}
    carry: dict[str, float | None] = {a: None for a in addresses}
    points: list[list] = []
    for ts in grid:
        for a in addresses:
            series = per_addr[a]
            while idx[a] < len(series) and series[idx[a]][0] <= ts:
                carry[a] = series[idx[a]][1]
                idx[a] += 1
        vals = [c for c in carry.values() if c is not None]
        if vals:
            points.append([ts, round(sum(vals), 6)])
    return {"range": rng, "window": window, "scope": scope, "count": len(points), "points": points}
