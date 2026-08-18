"""collector.py — the portfolio RECONCILE loop (Phase 1: the holdings-based engine). Every _POLL_SECS it
re-syncs WHAT each tracked address holds from the source of truth into the local holdings ledger
(wallet_holding), then MARKS that ledger against the live price feed to refresh the instant value cache
(wallet_latest) and — rate-limited to _SNAPSHOT_SECS — appends a history point (portfolio_snapshot, the
chart curve). On an address's FIRST sight it still seeds the curve from HL's portfolio endpoint so the chart
has depth on day one.

The split that matters: the ONLY external calls happen here, in reconcile, at this slow cadence. The display
path (routes/me_portfolio via aggregate.mark) re-prices the SAME ledger against the live mids the
aa-price-collector already maintains, so it ticks with the market at zero exchange cost — no matter how fast
it's read or how many people watch. See the build spec (portfolio-engine-spec).

Reconcile is per-PROVIDER and fail-soft: a provider that can't reach its venue RAISES, and we keep that
provider's prior ledger rows (never a false dip); a provider that returns [] genuinely holds nothing, so its
slot is cleared (a closed position drops out). A wallet with no ledger rows at all this cycle is skipped
rather than written as $0. One process serves every account; the dashboard reads the local mirror, never HL
per request — the same three-tier pattern as the candle + price collectors.

Runs as systemd aa-portfolio-collector. Run: `python -m app.services.portfolio.collector`.
"""
from __future__ import annotations

import logging
import os
import time

from app.core import error_log
from app.services.hl import hl_activity, hl_portfolio
from app.services.identity import wallets as wallets_service
from app.services.portfolio import activity_store, mark, pending_transfers, snapshots
from app.services.portfolio.providers import HOLDINGS_PROVIDERS

_POLL_SECS = int(os.environ.get("PORTFOLIO_POLL_SECS", "60"))
_SNAPSHOT_SECS = int(os.environ.get("PORTFOLIO_SNAPSHOT_SECS", "300"))
_ACTIVITY_SECS = int(os.environ.get("PORTFOLIO_ACTIVITY_SECS", "300"))
# Re-fetch a small window before the newest stored event so a fill landing right at the cursor is never
# missed; INSERT OR IGNORE dedupes the overlap.
_ACTIVITY_OVERLAP_MS = 60 * 60 * 1000

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("portfolio_collector")


def _reconcile(address: str, now_ms: int) -> bool:
    """Re-sync the ledger for one address by running every provider. Returns True if at least one provider
    succeeded this cycle (so the ledger is fresh enough to mark). A provider raising is an outage: log it and
    keep its prior rows; the other providers still update."""
    any_ok = False
    for provider in HOLDINGS_PROVIDERS:
        try:
            holdings = provider.fetch(address)
            snapshots.replace_provider_holdings(address, provider.venue, provider.networks,
                                                holdings, now_ms)
            any_ok = True
        except Exception as e:   # noqa: BLE001 — one provider's outage must not stall the others
            log.info("provider %s/%s failed for %s (keeping prior rows): %s",
                     provider.venue, ",".join(provider.networks), address, e)
    return any_ok


def _seed_from_hl(address: str) -> int:
    """Backfill the curve from HL's portfolio endpoint (allTime account value) the first time we see an
    address, so the chart has depth immediately. HL returns only the combined value → components NULL."""
    try:
        hist = hl_portfolio.get_history(address)
    except hl_portfolio.HLBalanceError as e:
        log.info("seed skipped for %s (HL portfolio unreachable): %s", address, e)
        return 0
    points = hist.get("windows", {}).get("allTime", {}).get("account_value", [])
    return snapshots.record_many(address, [(int(t), float(v)) for t, v in points])


def _refresh_pnl(address: str) -> None:
    """Cache HL's DEPOSIT-ADJUSTED pnl series (all windows), BOTH scopes — combined (spot+perp, for the
    account-wide hero) and perp-only (for the Perps-domain chart) — so the display path is a fast local
    read instead of an HL call per click. HL emits both series on the same timestamp grid per window; merge
    them onto that grid so one cached row carries both values. Same HL portfolio call the seed uses;
    best-effort."""
    try:
        hist = hl_portfolio.get_history(address)
    except hl_portfolio.HLBalanceError as e:
        log.info("pnl refresh skipped for %s: %s", address, e)
        return
    for window, data in (hist.get("windows") or {}).items():
        combined = {int(t): float(v) for t, v in (data.get("pnl") or [])}
        perp = {int(t): float(v) for t, v in (data.get("perp_pnl") or [])}
        all_ts = sorted(set(combined) | set(perp))
        points = [(t, combined.get(t), perp.get(t)) for t in all_ts]
        snapshots.replace_pnl(address, window, points)


# In-memory "last activity fetch" cursor per address (not persisted — a restart just re-fetches once, cheaply,
# on the next cycle). Gates the activity mirror to _ACTIVITY_SECS so we don't pull fills every 60s poll.
_last_activity_fetch: dict[str, int] = {}


def _reconcile_activity(address: str, now_ms: int, force: bool = False) -> None:
    """INCREMENTALLY mirror this address's HL activity (fills / funding / ledger) into the local store, gated
    to _ACTIVITY_SECS. First sight → full pull (since=0); thereafter fetch only events since the newest stored
    one (minus an overlap the dedupe absorbs). `force` bypasses the cadence gate (used by the on-demand
    reconcile right after a trade, so the new fill shows immediately). Fail-soft: a bad read never stalls."""
    last_fetch = _last_activity_fetch.get(address)
    # Fetch on the first attempt this process-run, then only every _ACTIVITY_SECS — so a never-traded wallet
    # (which never sets has_fills) is still gated by cadence, not re-pulled every 60s poll.
    if not force and last_fetch is not None and now_ms - last_fetch < _ACTIVITY_SECS * 1000:
        return
    if activity_store.has_fills(address):
        last_ev = activity_store.last_event_time(address)
        since = max(0, (last_ev or 0) - _ACTIVITY_OVERLAP_MS)
    else:
        since = 0   # first sight (or genuinely never traded) → full pull
    _last_activity_fetch[address] = now_ms   # mark attempted up front so a failure still honors the cadence
    try:
        raw = hl_activity.fetch_raw(address, since_ms=since)
    except hl_activity.HLBalanceError as e:
        log.info("activity fetch skipped for %s: %s", address, e)
        return
    activity_store.append_events(address, raw.get("fills") or [], raw.get("funding") or [],
                                 raw.get("ledger") or [])
    # Every ledger refresh is also a chance to notice a pending Arbitrum<->HL transfer has landed --
    # cheap even when nothing's pending (pending_transfers.settle_matching short-circuits on an empty query).
    pending_transfers.settle_matching(address)


def update_once() -> int:
    """One reconcile+mark pass over every tracked address. Returns the number of history rows appended."""
    now = int(time.time() * 1000)
    n_snap = 0
    for address in wallets_service.all_hl_addresses():
        try:
            if not snapshots.has_any(address):
                seeded = _seed_from_hl(address)
                if seeded:
                    log.info("seeded %d history points for %s", seeded, address)

            _reconcile(address, now)
            _reconcile_activity(address, now)
            rows = snapshots.get_holdings([address]).get(address)
            if not rows:
                # Nothing in the ledger (never reconciled / genuinely empty / total outage) — don't write a
                # false $0. A fresh wallet just waits for a successful reconcile.
                continue

            res = mark.mark_holdings(rows)
            if res["unpriced"]:
                # We refreshed the ledger, but couldn't fully price it this cycle (a stale/empty mids window
                # or a genuinely feed-less asset). Don't PERSIST an undervalued point — that would carve a
                # false dip into the curve. Keep the last good value; a later cycle marks it once prices return.
                log.warning("skipping value write for %s (unpriced: %s)", address, res["unpriced"])
                continue
            books = res["books"]
            snapshots.update_latest(address, now, res["value"], books["spot_usdc"],
                                    books["perp_value"], books["onchain_usdc"])
            need_pnl = not snapshots.has_pnl(address)   # seed the pnl cache once if it's empty
            last = snapshots.last_snapshot_ts(address)
            if last is None or now - last >= _SNAPSHOT_SECS * 1000:
                snapshots.record_snapshot(address, now, res["value"], books["spot_usdc"],
                                          books["perp_value"], books["onchain_usdc"])
                n_snap += 1
                need_pnl = True   # and refresh it on the snapshot cadence thereafter
            if need_pnl:
                _refresh_pnl(address)
        except Exception as e:   # noqa: BLE001 — one bad wallet must not stall the rest
            error_log.record(e, service="portfolio-collector", event="portfolio_update", address=address)
            log.warning("portfolio update failed for %s: %s", address, e)
    return n_snap


def reconcile_address_now(address: str, force_activity: bool = False) -> dict:
    """On-demand reconcile of ONE address — called the moment a wallet is added (routes/wallets.py) or a trade
    is placed (routes/trade.py) so its portfolio + trade history show INSTANTLY instead of waiting for the next
    background cycle. Same steps as one iteration of update_once for this address, with ONE deliberate
    difference: when every provider SUCCEEDS but the wallet holds nothing (a genuinely empty fresh wallet), we
    write an explicit $0 to wallet_latest. The background loop skips that (an empty result there could be a
    transient outage, and a false $0 would carve a dip into the curve); here a FULL success means it really is
    empty, so $0 is correct and lets the UI drop its "syncing" state at once. `force_activity` bypasses the
    activity cadence gate (after a trade, so the new fill mirrors immediately). Best-effort: never raises —
    a failure just leaves the wallet to the next cycle. Returns {ok, value}."""
    now = int(time.time() * 1000)
    try:
        if not snapshots.has_any(address):
            _seed_from_hl(address)
        any_ok = _reconcile(address, now)
        _reconcile_activity(address, now, force=force_activity)
        rows = snapshots.get_holdings([address]).get(address)
        if rows:
            res = mark.mark_holdings(rows)
            if res["unpriced"]:
                return {"ok": False, "value": None}   # prices missing this instant; next cycle marks it
            books = res["books"]
            snapshots.update_latest(address, now, res["value"], books["spot_usdc"],
                                    books["perp_value"], books["onchain_usdc"])
            if snapshots.last_snapshot_ts(address) is None:
                snapshots.record_snapshot(address, now, res["value"], books["spot_usdc"],
                                          books["perp_value"], books["onchain_usdc"])
            if not snapshots.has_pnl(address):
                _refresh_pnl(address)
            return {"ok": True, "value": res["value"]}
        if any_ok:
            # every provider reported cleanly and there's nothing held → a real empty wallet: show $0 now.
            snapshots.update_latest(address, now, 0.0, 0.0, 0.0, 0.0)
            return {"ok": True, "value": 0.0}
        return {"ok": False, "value": None}   # outage — leave it; the background loop will retry
    except Exception as e:   # noqa: BLE001 — the wallet is already saved; never fail its creation over this
        log.warning("on-demand reconcile failed for %s: %s", address, e)
        return {"ok": False, "value": None}


def main() -> None:
    log.info("portfolio collector (holdings engine) starting, poll=%ss, snapshot=%ss, activity=%ss, "
             "providers=%s", _POLL_SECS, _SNAPSHOT_SECS, _ACTIVITY_SECS,
             [p.venue + "/" + ",".join(p.networks) for p in HOLDINGS_PROVIDERS])
    while True:
        try:
            n = update_once()
            log.info("reconcile cycle: %d snapshot rows written", n)
        except Exception as e:   # noqa: BLE001 — a collector must never die; log and keep polling
            log.warning("reconcile cycle failed: %s", e)
        time.sleep(_POLL_SECS)


if __name__ == "__main__":
    main()
