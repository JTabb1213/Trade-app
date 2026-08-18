// portfolio.ts — calls to the backend's sql-backed routes (routes/portfolio.py): computed stats,
// the ingested fills/events blotter, and the manual refresh trigger.
import { apiGet, apiPost } from './client';

export type AccountStats = {
  account: string;
  n_closes: number;
  win_rate: number | null;
  profit_factor: number | null;
  net_pnl: number;
  total_fees: number;
  /** closed fills on this account whose coin isn't in the strategy's own configured universe --
   * manual trades, leftover pre-deploy test fills, etc. -- already excluded from the stats above. */
  n_excluded_outside_universe: number;
};

export type Fill = {
  tid: number;
  account: string;
  coin: string;
  side: string;
  px: number;
  sz: number;
  time_ms: number;
  fee: number;
  fee_token: string;
  closed_pnl: number;
  dir: string;
  oid: number;
  hash: string;
};

export function getStats(account: string): Promise<AccountStats> {
  return apiGet<AccountStats>(`/portfolio/${account}/stats`);
}

export function getFills(account: string, limit = 25): Promise<Fill[]> {
  return apiGet<Fill[]>(`/portfolio/${account}/fills?limit=${limit}`);
}

export function refreshAll(): Promise<Record<string, number>> {
  return apiPost<Record<string, number>>('/portfolio/refresh');
}
