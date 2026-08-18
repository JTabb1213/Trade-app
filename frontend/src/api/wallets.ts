// wallets.ts — the logged-in user's own wallets (backend's routes/wallets.py). Every call needs the
// session token; see api/auth.ts for how it's obtained/stored.
import { apiDelete, apiGet, apiPost } from './client';

export type Wallet = {
  id: number;
  venue: string;
  chain: string | null;
  address: string;
  label: string | null;
  custody_mode: string;
  created_at: string;
  // the book (sub_account) this wallet is filed under
  sub_account_id: number;
  sub_account: string;
  // true once an HL agent (API) key is attached — the wallet can place/close trades from the UI.
  // Trade-only authority: this key can never withdraw or transfer (see db/PASTE_KEY_FLOW.md).
  trade_enabled: boolean;
};

export type SpotBalance = {
  usdc: number;
  balances: { coin: string; total: number; hold: number }[];
};

export function listWallets(token: string): Promise<Wallet[]> {
  return apiGet<Wallet[]>('/wallets', token);
}

export function addWallet(
  token: string,
  wallet: { venue: string; address: string; chain?: string; label?: string; sub_account_id?: number }
): Promise<Wallet> {
  return apiPost<Wallet>('/wallets', wallet, token);
}

// Move a wallet into a different book (sub_account) under the same account.
export function moveWallet(token: string, walletId: number, subAccountId: number): Promise<Wallet> {
  return apiPost<Wallet>(`/wallets/${walletId}/move`, { sub_account_id: subAccountId }, token);
}

export function deleteWallet(token: string, walletId: number): Promise<{ ok: boolean }> {
  return apiDelete<{ ok: boolean }>(`/wallets/${walletId}`, token);
}

export function getBalance(token: string, walletId: number): Promise<SpotBalance> {
  return apiGet<SpotBalance>(`/wallets/${walletId}/balance`, token);
}

// Enable trading on a wallet by attaching an HL agent (API) key. The backend validates the key is an
// approved, unexpired agent for the address (HL extraAgents) before storing it encrypted, so a wrong
// or expired key comes back as a 400 with a readable message. Returns the updated wallet.
export function setTradeKey(token: string, walletId: number, agentKey: string): Promise<Wallet> {
  return apiPost<Wallet>(`/wallets/${walletId}/trade-key`, { agent_key: agentKey }, token);
}

// Disable trading: clear the stored agent key. Idempotent.
export function removeTradeKey(token: string, walletId: number): Promise<Wallet> {
  return apiDelete<Wallet>(`/wallets/${walletId}/trade-key`, token);
}

export type Position = {
  symbol: string;
  dex: 'main' | 'xyz';
  side: 'long' | 'short';
  size: number;
  entry_px: number;
  unrealized_pnl: number;
  liquidation_px: number | null;
  leverage: number | null;
  isolated: boolean;
  margin_used: number;
};

export type Positions = {
  positions: Position[];
  withdrawable: number;
};

// Live positions read — keyless, works even before trading is enabled on the wallet.
export function getPositions(token: string, walletId: number): Promise<Positions> {
  return apiGet<Positions>(`/wallets/${walletId}/positions`, token);
}

export type OrderResult = {
  symbol: string;
  dex: string;
  side: 'buy' | 'sell';
  qty: number;
  avg_px: number;
  leverage: number;
  isolated: boolean;
};

// Place a market order using the wallet's stored agent key. `dex`: '' = crypto (main), 'xyz' = stocks.
export function placeOrder(
  token: string,
  walletId: number,
  order: {
    dex: string;
    coin: string;
    side: 'buy' | 'sell';
    notional_usd: number;
    leverage?: number;
    isolated?: boolean;
    slippage?: number;
  }
): Promise<OrderResult> {
  return apiPost<OrderResult>(`/wallets/${walletId}/orders`, order, token);
}

export type CloseResult = { symbol: string; dex: string; qty: number; avg_px: number };

// Fully close (reduce-only) a position using the wallet's stored agent key.
export function closePosition(
  token: string,
  walletId: number,
  position: { dex: string; coin: string; slippage?: number }
): Promise<CloseResult> {
  return apiPost<CloseResult>(`/wallets/${walletId}/positions/close`, position, token);
}
