"""snapshots.py — read/write helpers for the portfolio-value mirror (portfolio.db). WRITE side is the
aa-portfolio-collector service; READ side is aggregate.py (the /me/portfolio routes). Everything here is
keyed by ADDRESS: one value series per address serves every account that tracks it. Connections are opened
per call (like the rest of the codebase) — fine at the collector's cadence and the routes' handful of reads.
"""
from __future__ import annotations

from app.services.portfolio.db import get_conn


def has_any(address: str) -> bool:
    """Whether we've ever stored a snapshot for this address — the collector's "first sight" test (which
    triggers the one-time HL seed)."""
    conn = get_conn()
    try:
        return conn.execute("SELECT 1 FROM portfolio_snapshot WHERE wallet_address = ? LIMIT 1",
                            (address,)).fetchone() is not None
    finally:
        conn.close()


def last_snapshot_ts(address: str) -> int | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT MAX(ts_ms) AS t FROM portfolio_snapshot WHERE wallet_address = ?",
                          (address,)).fetchone()
        return row["t"]
    finally:
        conn.close()


def record_snapshot(address: str, ts_ms: int, account_value: float, spot_usdc: float | None,
                    perp_value: float | None, onchain_usdc: float | None) -> None:
    """Append a history point (idempotent on (address, ts_ms))."""
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO portfolio_snapshot "
                "(wallet_address, ts_ms, account_value, spot_usdc, perp_value, onchain_usdc) "
                "VALUES (?,?,?,?,?,?)",
                (address, int(ts_ms), float(account_value), spot_usdc, perp_value, onchain_usdc))
    finally:
        conn.close()


def record_many(address: str, points: list[tuple[int, float]]) -> int:
    """Bulk-append (ts_ms, account_value) history points with NULL components — the HL seed path."""
    if not points:
        return 0
    conn = get_conn()
    try:
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO portfolio_snapshot "
                "(wallet_address, ts_ms, account_value, spot_usdc, perp_value, onchain_usdc) "
                "VALUES (?,?,?,NULL,NULL,NULL)",
                [(address, int(t), float(v)) for t, v in points])
    finally:
        conn.close()
    return len(points)


def update_latest(address: str, ts_ms: int, account_value: float, spot_usdc: float | None,
                  perp_value: float | None, onchain_usdc: float | None) -> None:
    """Overwrite the 1-row latest cache (the instant hero number)."""
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO wallet_latest "
                "(wallet_address, ts_ms, account_value, spot_usdc, perp_value, onchain_usdc) "
                "VALUES (?,?,?,?,?,?)",
                (address, int(ts_ms), float(account_value), spot_usdc, perp_value, onchain_usdc))
    finally:
        conn.close()


def get_latest(addresses: list[str]) -> dict[str, dict]:
    """{address: {ts_ms, account_value, spot_usdc, perp_value, onchain_usdc}} for those that have a cached
    latest. Missing addresses (never snapshotted yet) simply aren't in the result."""
    if not addresses:
        return {}
    conn = get_conn()
    try:
        qs = ",".join("?" * len(addresses))
        rows = conn.execute(
            f"SELECT wallet_address, ts_ms, account_value, spot_usdc, perp_value, onchain_usdc "
            f"FROM wallet_latest WHERE wallet_address IN ({qs})", tuple(addresses)).fetchall()
    finally:
        conn.close()
    return {r["wallet_address"]: dict(r) for r in rows}


def read_series(address: str, since_ms: int) -> list[tuple[int, float]]:
    """(ts_ms, account_value) points for an address at/after since_ms, oldest→newest."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT ts_ms, account_value FROM portfolio_snapshot WHERE wallet_address = ? "
            "AND ts_ms >= ? ORDER BY ts_ms", (address, int(since_ms))).fetchall()
    finally:
        conn.close()
    return [(r["ts_ms"], r["account_value"]) for r in rows]


def value_before(address: str, ts_ms: int) -> float | None:
    """The last account_value at or before ts_ms — the forward-fill seed so a series that starts before a
    window still contributes a value at the window's left edge."""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT account_value FROM portfolio_snapshot WHERE wallet_address = ? AND ts_ms <= ? "
            "ORDER BY ts_ms DESC LIMIT 1", (address, int(ts_ms))).fetchone()
        return row["account_value"] if row else None
    finally:
        conn.close()


# ---- holdings ledger (Phase 1) --------------------------------------------------------------------------
# WRITE side = the reconcile loop in collector.py (one provider at a time); READ side = mark.py via
# aggregate.py. Rows are replaced per (venue, network) SLOT so one provider's outage never wipes another's
# holdings (see providers.py for the outage-vs-empty contract).

def replace_provider_holdings(address: str, venue: str, networks: tuple[str, ...],
                              holdings: list, synced_at: int) -> None:
    """Atomically overwrite exactly the rows a provider owns (its venue × its networks) with a fresh fetch.
    Deleting the slot first means a now-empty result correctly clears a closed position / spent balance.
    `holdings` is a list of providers.Holding."""
    if not networks:
        return
    conn = get_conn()
    try:
        with conn:
            qs = ",".join("?" * len(networks))
            conn.execute(
                f"DELETE FROM wallet_holding WHERE wallet_address = ? AND venue = ? AND network IN ({qs})",
                (address, venue, *networks))
            if holdings:
                conn.executemany(
                    "INSERT INTO wallet_holding "
                    "(wallet_address, venue, network, kind, asset, quantity, entry_price, leverage, "
                    "margin_used, synced_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [(address, h.venue, h.network, h.kind, h.asset, float(h.quantity),
                      (None if h.entry_price is None else float(h.entry_price)),
                      (None if h.leverage is None else float(h.leverage)),
                      (None if h.margin_used is None else float(h.margin_used)), int(synced_at))
                     for h in holdings])
    finally:
        conn.close()


def replace_pnl(address: str, window: str,
                points: list[tuple[int, float | None, float | None]]) -> None:
    """Overwrite the cached deposit-adjusted PnL series for one (address, window) — the collector calls this
    each refresh with HL's latest pnlHistory. `points` = (ts_ms, combined_pnl, perp_only_pnl); either value
    may be None for a given timestamp."""
    conn = get_conn()
    try:
        with conn:
            conn.execute("DELETE FROM portfolio_pnl WHERE wallet_address = ? AND window = ?",
                         (address, window))
            if points:
                conn.executemany(
                    "INSERT INTO portfolio_pnl (wallet_address, window, ts_ms, pnl, perp_pnl) "
                    "VALUES (?,?,?,?,?)",
                    [(address, window, int(t), (None if p is None else float(p)),
                      (None if pp is None else float(pp))) for t, p, pp in points])
    finally:
        conn.close()


def has_pnl(address: str) -> bool:
    """Whether any pnl is cached for this address yet — lets the collector seed it once on first deploy /
    first sight without waiting for the snapshot cadence."""
    conn = get_conn()
    try:
        return conn.execute("SELECT 1 FROM portfolio_pnl WHERE wallet_address = ? LIMIT 1",
                            (address,)).fetchone() is not None
    finally:
        conn.close()


def read_pnl(address: str, window: str, scope: str = "combined") -> list[tuple[int, float]]:
    """(ts_ms, pnl) points for one address+window, oldest→newest. scope='combined' (spot+perp, the
    account-wide figure) or 'perp' (perp dexes only, for the Perps-domain chart). Rows where that scope's
    value is NULL are skipped rather than surfaced as a fake $0."""
    col = "perp_pnl" if scope == "perp" else "pnl"
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT ts_ms, {col} AS v FROM portfolio_pnl WHERE wallet_address = ? AND window = ? "
            f"AND {col} IS NOT NULL ORDER BY ts_ms",
            (address, window)).fetchall()
    finally:
        conn.close()
    return [(r["ts_ms"], r["v"]) for r in rows]


def get_holdings(addresses: list[str]) -> dict[str, list[dict]]:
    """{address: [ {venue, network, kind, asset, quantity, entry_price, synced_at}, ... ]} for the given
    addresses. An address with no ledger rows yet simply isn't a key — the caller falls back to wallet_latest
    so a not-yet-reconciled wallet never marks to $0."""
    if not addresses:
        return {}
    conn = get_conn()
    try:
        qs = ",".join("?" * len(addresses))
        rows = conn.execute(
            f"SELECT wallet_address, venue, network, kind, asset, quantity, entry_price, leverage, "
            f"margin_used, synced_at FROM wallet_holding WHERE wallet_address IN ({qs})",
            tuple(addresses)).fetchall()
    finally:
        conn.close()
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["wallet_address"], []).append(dict(r))
    return out
