// mePortfolio.ts — the logged-in account's AGGREGATE portfolio (backend routes/me_portfolio.py): the
// grand total across every wallet you own + the summed value curve for the Robinhood-style chart.
// Session-gated (needs the token). Reads the local snapshot mirror the aa-portfolio-collector fills, so
// these are fast local reads, never HL per request. Single-wallet drill-down still uses api/lookup.ts.
import { apiGet } from './client';

// cash = free USDC (HL spot + on-chain); spot = coins/shares held outright; perp = the whole perp book
// (collateral + unrealized PnL). Present only when the wallet was marked live from its holdings ledger.
export type ValueBreakdown = {
  cash: number;
  spot: number;
  perp: number;
};

// An asset no price source could value this tick — surfaced, never silently counted as $0.
export type UnpricedHolding = {
  asset: string;
  network: string;
  kind: string;
};

export type WalletValue = {
  wallet_id: number;
  label: string | null;
  address: string | null;
  value: number | null; // live-marked total (holdings × price), or last cached value, or null if never read
  updated_at: number | null; // ms epoch: holdings sync time (live) or cache write time
  breakdown?: ValueBreakdown | null; // cash/spot/perp split when marked live from the ledger
  unpriced?: UnpricedHolding[]; // holdings with no available price this tick
  // USD mid-transfer on the Arbitrum<->HL bridge (a Deposit/Withdraw that hasn't landed yet). NOT already
  // included in `value`/`breakdown` — add it in for a "total including what's in transit" figure.
  pending_cash?: number;
};

// A book (sub_account) with its wallets nested under it. value = sum of its wallets (null if none read yet).
export type SubAccountGroup = {
  id: number | null;
  name: string | null;
  value: number | null;
  updated_at: number | null;
  wallets: WalletValue[]; // biggest value first
};

export type PortfolioOverview = {
  total: number | null; // sum across books that have a value; null if none yet
  updated_at: number | null; // newest per-wallet read time
  priced_through?: 'live' | 'cache'; // 'live' = marked from the holdings ledger this request; else last cache
  sub_accounts: SubAccountGroup[]; // biggest book first
};

export type PortfolioRange = '1D' | '1W' | '1M' | '1Y' | 'ALL';

export type PortfolioHistory = {
  range: PortfolioRange;
  interval_ms: number;
  count: number;
  points: [number, number][]; // [ts_ms, total_value], oldest -> newest
};

export function getPortfolioOverview(token: string): Promise<PortfolioOverview> {
  return apiGet<PortfolioOverview>('/me/portfolio', token);
}

// ---- per-asset holdings (the domain drill-down: Cash / Coins / Perps) ----
// One line per asset, marked LIVE from the holdings ledger. `value` is the line's contribution to its
// domain total (a perp line's value is its UNREALIZED PnL; its collateral is a separate 'perps' cash line),
// so summing a domain's lines equals the overview's breakdown for that domain.
export type Holding = {
  domain: 'cash' | 'coins' | 'perps';
  kind: 'cash' | 'spot' | 'perp';
  asset: string; // 'USDC' for cash; the bare ticker otherwise ('SOL','TSLA')
  network: string;
  location?: string; // cash only: 'HL spot' | 'Arbitrum' | 'xyz collateral' | …
  quantity: number;
  price: number | null;
  value: number | null; // null when unpriced this tick
  priced: boolean;
  // perp lines only:
  direction?: 'long' | 'short';
  entry_price?: number;
  notional?: number; // position value = |size| × mark
  upnl?: number; // unrealized (mark-to-market) only
  leverage?: number | null;
  margin_used?: number | null;
  realized_pnl?: number; // fees + funding so far
  all_in_pnl?: number; // upnl + realized (the number `value` carries for perp rows)
  cost_basis?: number; // entry × |size|, for % P&L
};

export type WalletHoldings = {
  wallet_id: number;
  label: string | null;
  address: string | null;
  sub_account: string | null;
  sub_account_id: number | null;
  cash: number;
  coins: number;
  perps: number;
  total: number | null;
  holdings: Holding[];
};

export function getPortfolioHoldings(token: string): Promise<{ wallets: WalletHoldings[] }> {
  return apiGet<{ wallets: WalletHoldings[] }>('/me/portfolio/holdings', token);
}

export function getPortfolioHistory(token: string, range: PortfolioRange): Promise<PortfolioHistory> {
  return apiGet<PortfolioHistory>(`/me/portfolio/history?range=${range}`, token);
}

// Deposit-adjusted PnL over time (HL's pnlHistory, cached server-side) — deposits/withdrawals don't move it.
// scope 'combined' = spot+perp, the account-wide figure (the home hero); 'perp' = perp dexes only (the
// Perps-domain chart) — NOT the same number for a wallet holding spot/cash alongside its perp book.
export type PnlScope = 'combined' | 'perp';
export type PortfolioPnl = {
  range: PortfolioRange;
  window: string;
  scope: PnlScope;
  count: number;
  points: [number, number][]; // [ts_ms, pnl], oldest -> newest
};

export function getPortfolioPnl(
  token: string,
  range: PortfolioRange,
  scope: PnlScope = 'combined',
): Promise<PortfolioPnl> {
  return apiGet<PortfolioPnl>(`/me/portfolio/pnl?range=${range}&scope=${scope}`, token);
}
