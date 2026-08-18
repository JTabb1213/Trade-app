// hyperliquid.ts — calls to the backend's live-only HL routes (routes/hyperliquid.py). No storage
// on the backend side; every call here hits Hyperliquid fresh.
import { apiGet } from './client';

export type AccountState = {
  marginSummary: {
    accountValue: string;
    totalMarginUsed: string;
  };
  withdrawable: string;
  assetPositions: unknown[];
  /** dex-margin accountValue + spot free USDC -- the number to show as "equity". Some accounts
   * (the stock-perp bots) keep working capital split across a builder dex and spot; this is the
   * one figure that's always the full picture regardless of that split. */
  total_equity: number;
  spot_free_usdc: number;
};

export function listAccounts(): Promise<string[]> {
  return apiGet<string[]>('/accounts');
}

export function getAccountState(account: string): Promise<AccountState> {
  return apiGet<AccountState>(`/accounts/${account}/state`);
}
