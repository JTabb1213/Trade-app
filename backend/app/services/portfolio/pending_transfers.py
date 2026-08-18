"""pending_transfers.py — tracks Arbitrum<->Hyperliquid bridge transfers (Deposit / Withdraw) between being
INITIATED (the relay call succeeded) and actually SETTLING (a matching real event lands in the local ledger
mirror, activity_store.wallet_ledger -- see hl_activity._LEDGER_LABELS's 'deposit'/'withdraw' types). This is
deliberately scoped to the Arbitrum<->HL bridge only, NOT HL-internal transfers (Fund/usdSend) -- those settle
atomically inside Hyperliquid's own ledger with no real "in transit" window worth tracking.

Detection reuses the ledger mirror the activity system already maintains -- no separate polling loop or extra
HL call. The collector calls settle_matching() every time it refreshes a wallet's ledger (collector.py's
_reconcile_activity), whether on its normal cadence or the on-demand kick each route below fires right after
a transfer is submitted.

Rows are never deleted, only flipped 'pending' -> 'settled' -- a free transfer history, the same reasoning
wallet_ledger itself is append-only. A pending row older than _STALE_MS just stops being SUMMED as pending
(sum_pending) rather than being swept/deleted -- so a transfer that (for whatever reason) never gets a
matching ledger event can't freeze the displayed number wrong forever, without needing a cleanup job."""
from __future__ import annotations

import time

from app.services.portfolio import activity_store
from app.services.portfolio.db import get_conn

_STALE_MS = 24 * 60 * 60 * 1000   # stop counting a never-settled transfer as pending after this long
# Tolerance when matching a pending amount against the landed ledger event's usdc/amount. A deposit's
# amount_usd is the EXACT net bridged figure (hl_deposit.submit_deposit's `deposited_usd`), so this mostly
# just absorbs float rounding; a withdraw's amount_usd is the GROSS signed amount, and we're not certain
# whether HL's own ledger records gross or net of its flat withdraw fee, so the wider tolerance covers both.
_AMOUNT_TOLERANCE_USD = 1.5
_LEDGER_TYPE = {"deposit": "deposit", "withdraw": "withdraw"}


def _num(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def create_pending(wallet_address: str, direction: str, amount_usd: float) -> int:
    """Record a just-initiated transfer as pending. `direction`: 'deposit' (Arbitrum->HL) or 'withdraw'
    (HL->Arbitrum). Returns the new row id."""
    now_ms = int(time.time() * 1000)
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO pending_transfer (wallet_address, direction, amount_usd, initiated_at, status) "
                "VALUES (?,?,?,?,'pending')", (wallet_address, direction, amount_usd, now_ms))
            return cur.lastrowid
    finally:
        conn.close()


def settle_matching(wallet_address: str) -> int:
    """Check this wallet's open pending rows against its stored ledger, flipping any with a matching real
    settlement event to 'settled'. Returns how many were settled. Cheap even called on every reconcile: a
    wallet rarely has more than one or two in-flight transfers, and the first query short-circuits to 0 for
    every wallet with nothing pending."""
    conn = get_conn()
    try:
        pending = conn.execute(
            "SELECT id, direction, amount_usd, initiated_at FROM pending_transfer "
            "WHERE wallet_address = ? AND status = 'pending'", (wallet_address,)).fetchall()
        if not pending:
            return 0
        ledger = activity_store.read_ledger(wallet_address)
        settled_ids = []
        for row in pending:
            want_type = _LEDGER_TYPE.get(row["direction"])
            for ev in ledger:
                d = ev.get("delta") or {}
                if d.get("type") != want_type:
                    continue
                if int(ev.get("time", 0)) < row["initiated_at"]:
                    continue   # a settlement can't predate the transfer that caused it
                amt = abs(_num(d.get("usdc") if d.get("usdc") is not None else d.get("amount")))
                if abs(amt - row["amount_usd"]) <= _AMOUNT_TOLERANCE_USD:
                    settled_ids.append(row["id"])
                    break
        if settled_ids:
            with conn:
                conn.executemany("UPDATE pending_transfer SET status='settled' WHERE id=?",
                                 [(i,) for i in settled_ids])
        return len(settled_ids)
    finally:
        conn.close()


def sum_pending(wallet_address: str) -> float:
    """Open (not settled, not stale) pending USD for one wallet -- add this to its live balance to get the
    TOTAL the user actually owns (available now + in transit)."""
    cutoff = int(time.time() * 1000) - _STALE_MS
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT COALESCE(SUM(amount_usd), 0) AS s FROM pending_transfer "
            "WHERE wallet_address = ? AND status = 'pending' AND initiated_at >= ?",
            (wallet_address, cutoff)).fetchone()
        return round(row["s"], 6)
    finally:
        conn.close()
