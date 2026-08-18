// subAccounts.ts — the logged-in user's "books" (sub_accounts): a P&L bucket that groups wallets and
// (later) subscribes to a strategy or trades manually. No keys live on a book. Backend: routes/sub_accounts.py.
import { apiDelete, apiGet, apiPost } from './client';

export type SubAccount = {
  id: number;
  name: string;
  mode: string; // 'manual' | 'strategy' | 'paper'
  created_at: string;
  wallet_count: number;
};

export function listSubAccounts(token: string): Promise<SubAccount[]> {
  return apiGet<SubAccount[]>('/sub-accounts', token);
}

export function createSubAccount(token: string, name: string, mode = 'manual'): Promise<SubAccount> {
  return apiPost<SubAccount>('/sub-accounts', { name, mode }, token);
}

// Delete an empty, non-Main book. Backend refuses (400) if it still holds wallets or is Main.
export function deleteSubAccount(token: string, id: number): Promise<{ ok: boolean }> {
  return apiDelete<{ ok: boolean }>(`/sub-accounts/${id}`, token);
}
