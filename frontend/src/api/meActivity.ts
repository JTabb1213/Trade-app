// meActivity.ts — the logged-in account's trading activity, served from the LOCAL activity mirror
// (backend routes/me_activity.py -> portfolio.db, filled by the aa-portfolio-collector). Fast local reads,
// no live Hyperliquid call per view — unlike api/activity.ts (/lookup/activity), which reads any address
// LIVE for the login-less Wallet Lookup tab. Reuses the RoundTrip/WalletActivity shapes from api/activity.ts.
import { apiGet } from './client';
import type { RoundTrip, WalletActivity } from './activity';

// One coin across every wallet you own — the asset chart page's Position + Trade history.
export type CoinActivity = {
  coin: string;
  open_positions: RoundTrip[];
  round_trips: RoundTrip[];
};

export function getCoinActivity(token: string, coin: string): Promise<CoinActivity> {
  return apiGet<CoinActivity>(`/me/activity?coin=${encodeURIComponent(coin)}`, token);
}

// One owned wallet's full activity — the Wallets-tab detail (replaces its old live /lookup/activity call).
export function getWalletActivityLocal(token: string, address: string): Promise<WalletActivity> {
  return apiGet<WalletActivity>(`/me/activity?address=${encodeURIComponent(address)}`, token);
}
