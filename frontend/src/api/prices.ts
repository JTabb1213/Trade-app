// prices.ts — live HL mid prices from the backend (GET /prices), fed by the aa-price-collector. Public.
// Poll every few seconds for the "live tip": the headline number + the animated newest bar on the chart.
// `age_secs` lets the UI flag a stale/dead feed. Mids are HL's exact strings (canonical scale).
import { apiGet } from './client';

export type PricesResponse = {
  updated_at: number;
  age_secs: number | null;
  count: number;
  mids: Record<string, string>;
};

export function fetchPrices(coins: string[]): Promise<PricesResponse> {
  const q = coins.length ? `?coins=${coins.map(encodeURIComponent).join(',')}` : '';
  return apiGet<PricesResponse>(`/prices${q}`);
}
