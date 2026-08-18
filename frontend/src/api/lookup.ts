// lookup.ts — the Wallet Lookup tab's data: type any public address, get its strategy subscription
// (if any) + on-chain / HL-spot / HL-perp balances. Login-less, read-only; from routes/lookup.py.
import { apiGet } from './client';

export type WalletSubscription = {
  account_name: string;
  account_active: number; // 0 | 1
  strategy: string | null; // null = a known account with no subscription yet
  trade_usd: number | null;
  leverage: number | null;
  isolated: number | null;
  subscription_active: number | null; // 0 | 1
};

export type WalletBalances = {
  onchain_usdc: number | null; // Arbitrum USDC in the wallet (the "non-HL side")
  hl_spot_usdc: number | null; // Hyperliquid spot USDC
  hl_perp: number | null; // Hyperliquid perp account value, summed across dexes
  hl_perp_by_dex: Record<string, number> | null; // e.g. { main: 0, xyz: 11.55 }
  total: number | null; // onchain + hl_spot + hl_perp, or null if any piece failed to load
};

export type WalletOverview = {
  address: string;
  subscriptions: WalletSubscription[]; // 0 or 1 rows; [] = not a registered account
  balances: WalletBalances;
  errors?: Record<string, string>; // per-source failures (fail-soft), absent when all reads succeeded
};

export function lookupWallet(address: string): Promise<WalletOverview> {
  return apiGet<WalletOverview>(`/lookup?address=${encodeURIComponent(address)}`);
}

// ---- performance history (the Robinhood-style chart) ----
// [timestamp_ms, value] pairs. `pnl` is DEPOSIT-ADJUSTED (external transfers netted out), so the
// performance line doesn't jump when you deposit/withdraw; `account_value` is the raw balance.
export type SeriesPoint = [number, number];

export type WalletWindow = {
  account_value: SeriesPoint[];
  pnl: SeriesPoint[];
};

// keyed by HL window name: day | week | month | allTime  (1D / 1W / 1M / ALL)
export type WalletHistory = {
  windows: Record<string, WalletWindow>;
};

export function getWalletHistory(address: string): Promise<WalletHistory> {
  return apiGet<WalletHistory>(`/lookup/history?address=${encodeURIComponent(address)}`);
}
