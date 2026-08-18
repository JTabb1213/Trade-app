// activity.ts — a WALLET's real trading activity, reconstructed from live Hyperliquid fills
// (services/accounts/hl_activity.py -> GET /lookup/activity). Deliberately wallet-only: the
// Strategies tab's per-trade view instead reads the detector's OWN logged trades (api/strategies.ts's
// EquityPoint) so it costs zero HL calls -- see StrategyCard.tsx.
import { apiGet } from './client';

// One whole trade: entry leg + exit leg paired, carrying its REAL cost. gross_pnl is HL's realized
// P&L (fees/funding excluded); net_pnl = gross - entry_fee - exit_fee + funding(signed, neg=paid).
export type RoundTrip = {
  coin: string; // bare ticker, e.g. "NVDA"
  coin_full: string; // dex-prefixed, e.g. "xyz:NVDA"
  direction: 'long' | 'short';
  status: 'closed' | 'open';
  open_time: number; // ms
  close_time: number | null; // ms; null while still open
  size: number;
  entry_px: number | null;
  exit_px: number | null;
  gross_pnl: number; // realized, excl. fees & funding
  entry_fee: number; // USDC cost of the entry leg (>= 0)
  exit_fee: number; // USDC cost of the exit leg (>= 0)
  funding: number; // signed USDC over the hold (negative = paid)
  net_pnl: number | null; // gross - fees + funding (REALIZED only; excludes unrealized for open positions)
  n_fills: number;
  // live enrichment on OPEN positions (from the holdings ledger mark; absent on closed trades):
  mark_px?: number | null;
  notional?: number | null; // position value = |size| × mark
  unrealized_pnl?: number | null; // mark-to-market; all-in P&L = net_pnl + unrealized_pnl
  leverage?: number | null;
  margin_used?: number | null;
};

// A non-trade ledger event: deposit / withdrawal / transfer / spot↔perp move.
export type Transfer = {
  time: number; // ms
  type: string; // raw HL delta.type
  label: string; // human label, e.g. "Deposit", "Transfer spot → xyz"
  usdc: number; // signed where it moves the wallet's net worth
  signed: boolean; // false = internal move (don't tint as in/out)
  detail: string | null;
};

export type ActivityTotals = {
  n_trades: number;
  gross_pnl: number;
  fees: number; // entry + exit fees, all trips
  funding: number; // signed
  net_pnl: number;
};

export type WalletActivity = {
  address: string;
  round_trips: RoundTrip[];
  open_positions: RoundTrip[];
  transfers: Transfer[];
  totals: ActivityTotals;
  errors?: Record<string, string>;
};

export function getWalletActivity(address: string): Promise<WalletActivity> {
  return apiGet<WalletActivity>(`/lookup/activity?address=${encodeURIComponent(address)}`);
}
