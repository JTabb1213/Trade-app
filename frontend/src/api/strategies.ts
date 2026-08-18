// strategies.ts — the Strategies tab's data: modelled per-strategy performance (the edge), from the
// backend's routes/strategies.py. Wallet-independent; net of a standardized assumed cost.
import { apiGet, apiPost } from './client';

// One completed trade as the detector itself logged it -- entry/exit price, side, and reason are
// only present on the newer app/bots/ StrategyLog schema (all 5 strategies shown here use it); no
// HL calls involved, this is pulled straight from the ingested detector log (analytics.db).
export type EquityPoint = {
  ts: string | null; // exit time
  symbol: string | null;
  net_pct: number; // gross_pct - assumed_cost_pct
  cum_pct: number;
  side: string | null;
  entry_time: string | null;
  entry_price: number | null;
  exit_price: number | null;
  gross_pct: number;
  reason: string | null; // exit reason, e.g. "tp" / "stop" / "trail"
};

export type StrategyMetrics = {
  strategy: string;
  label: string;
  direction: string;
  blurb: string;
  assumed_cost_pct: number;
  n_trades: number;
  win_rate: number | null; // fraction (0.5 = 50%)
  profit_factor: number | null;
  avg_net_pct: number | null; // percentage points
  total_net_pct: number | null; // percentage points
  total_gross_pct: number | null; // percentage points
  max_drawdown_pct: number | null; // percentage points
  calmar: number | null;
  active_since: string | null;
  since: string | null; // the applied 'trades on/after' cutoff, echoed back (null = all-time)
  active_accounts: number; // # of LIVE accounts currently subscribed to this strategy (accounts.db)
  equity_curve?: EquityPoint[]; // present on the detail endpoint, omitted from the list
};

// build ?cost_pct=&since= -- omit either when not set (since='' means all-time)
function query(costPct?: number, since?: string): string {
  const p = new URLSearchParams();
  if (costPct !== undefined) p.set('cost_pct', String(costPct));
  if (since) p.set('since', since);
  const s = p.toString();
  return s ? `?${s}` : '';
}

export function listStrategies(costPct?: number, since?: string): Promise<StrategyMetrics[]> {
  return apiGet<StrategyMetrics[]>(`/strategies${query(costPct, since)}`);
}

export function getStrategy(name: string, costPct?: number, since?: string): Promise<StrategyMetrics> {
  return apiGet<StrategyMetrics>(`/strategies/${name}${query(costPct, since)}`);
}

// re-ingest each live bot's detector round-trip log into the analytics store, so the next read
// reflects the latest completed trades. Returns {<strategy>_events: <row count>}.
export function refreshStrategies(): Promise<Record<string, number>> {
  return apiPost<Record<string, number>>('/strategies/refresh');
}
