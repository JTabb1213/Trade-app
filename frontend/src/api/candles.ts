// candles.ts — historical OHLCV for the chart, from the backend's local candle store (GET /candles).
// Public (no auth). `range` maps server-side to an interval (1D=5m … MAX=2w). Prices are HL-scale strings.
import { apiGet } from './client';

export type Candle = {
  open_time: number; // epoch ms, UTC, candle open
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type CandlesResponse = {
  symbol: string;
  range: string;
  interval: string;
  count: number;
  candles: Candle[];
};

export const RANGES = ['1D', '1W', '1M', '6M', '1Y', '5Y', 'MAX'] as const;
export type Range = (typeof RANGES)[number];

// category groups the Markets picker: 'crypto' | 'stocks' | 'etfs' | 'commodities' (from the backend).
export type SymbolInfo = { canonical: string; hl: string; category?: string };

// The coins the chart can show — every coin that has data in the store (with its live-feed symbol). Driven
// by the backend so adding coins is a server change only, not a hardcoded frontend list.
export function fetchSymbols(): Promise<{ symbols: SymbolInfo[] }> {
  return apiGet<{ symbols: SymbolInfo[] }>('/symbols');
}

// Per-asset max leverage (HL meta, cached server-side). The trade sheet caps its slider with this.
export function fetchLeverage(): Promise<{ leverage: Record<string, number> }> {
  return apiGet<{ leverage: Record<string, number> }>('/markets/leverage');
}

export function fetchCandles(symbol: string, range: Range): Promise<CandlesResponse> {
  return apiGet<CandlesResponse>(`/candles?symbol=${encodeURIComponent(symbol)}&range=${range}`);
}
