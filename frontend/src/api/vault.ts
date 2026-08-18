// vault.ts — cross-device sync of the browser's ENCRYPTED vault (owner keys + secret phrase as ciphertext
// the server can't read, plus a plaintext phrase index). Pulled on login, pushed on change. Backend:
// routes/vault.py. Orchestrated by api/vaultSync.ts, which ties these to keystore/session.ts.
import { apiGet, apiPost } from './client';

export type VaultItem = { name: string; value: string };

export function pullVault(token: string): Promise<VaultItem[]> {
  return apiGet<VaultItem[]>('/vault', token);
}

export function pushVaultItem(token: string, name: string, value: string): Promise<{ ok: boolean }> {
  return apiPost<{ ok: boolean }>('/vault', { name, value }, token);
}

export function deleteVaultItem(token: string, name: string): Promise<{ ok: boolean }> {
  return apiPost<{ ok: boolean }>('/vault/delete', { name }, token);
}

// Cloud-sync on/off for the account (the Security tab toggle). Off also purges the server-side ciphertext.
export function getSyncEnabled(token: string): Promise<{ enabled: boolean }> {
  return apiGet<{ enabled: boolean }>('/vault/sync', token);
}

export function setSyncEnabled(token: string, enabled: boolean): Promise<{ ok: boolean; enabled: boolean }> {
  return apiPost<{ ok: boolean; enabled: boolean }>('/vault/sync', { enabled }, token);
}
