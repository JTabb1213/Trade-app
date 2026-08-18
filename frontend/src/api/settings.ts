// settings.ts — logged-in account's settings (today: the trading-limits order cap, backend's
// routes/settings.py). PERPS-ONLY: this app has one order-placing action, and every order it can
// place is a Hyperliquid perpetual future (crypto or the stock-perp builder dex) — there's no spot
// trading UI, so this cap never applies to anything else.
import { apiGet, apiPut } from './client';

export type TradingLimits = { max_order_usd: number };

export function getTradingLimits(token: string): Promise<TradingLimits> {
  return apiGet<TradingLimits>('/me/settings', token);
}

export function setMaxOrderUsd(token: string, maxOrderUsd: number): Promise<TradingLimits> {
  return apiPut<TradingLimits>('/me/settings/trading-limits', { max_order_usd: maxOrderUsd }, token);
}
