// funding.ts — current HOURLY funding rates per HL perp from the backend (GET /funding). Public. allMids
// doesn't carry funding, so this is a separate, server-cached read. Rate is a decimal per hour (0.0000125 =
// 0.00125%/hr); positive = longs pay shorts, negative = shorts pay longs. Keys match the /prices feed (bare
// 'BTC', dex-qualified 'xyz:AAPL'), so look funding up by the same key you use for the mid. Non-perps are absent.
import { apiGet } from './client';

export type FundingResponse = {
  updated_at: number;
  age_secs: number | null;
  count: number;
  funding: Record<string, number>;
};

export function fetchFunding(coins: string[]): Promise<FundingResponse> {
  const q = coins.length ? `?coins=${coins.map(encodeURIComponent).join(',')}` : '';
  return apiGet<FundingResponse>(`/funding${q}`);
}
