// store.ts — where the encrypted key blobs live AT REST: the browser's localStorage, one entry per wallet
// address, value = the JSON of an EncryptedBlob (ciphertext only, never a readable key). Same storage the
// session token already uses (api/auth.ts).
//
// This is PER-BROWSER, PER-DEVICE, PER-ORIGIN. Importing a key in your Mac's Chrome does NOT put it on your
// iPhone's Safari — each browser holds its own encrypted copy, or none at all. That locality is the point:
// the key can never leak from a device it was never imported to. (localStorage is a flat key→string map,
// not an SQL database — there are no shared rows/columns and nothing syncs between devices.)

import type { EncryptedBlob } from './vault';

export const VAULT_PREFIX = 'aa_vault_';

function keyFor(address: string): string {
  return VAULT_PREFIX + address.toLowerCase();
}

export function saveVault(address: string, blob: EncryptedBlob): void {
  localStorage.setItem(keyFor(address), JSON.stringify(blob));
}

export function loadVault(address: string): EncryptedBlob | null {
  const raw = localStorage.getItem(keyFor(address));
  if (!raw) return null;
  try {
    const blob = JSON.parse(raw) as EncryptedBlob;
    // Ignore anything but the current v2 format — a stale v1 (old per-wallet-password) blob is treated as
    // absent so the wallet cleanly prompts for a fresh import instead of failing to decrypt later.
    return blob && blob.v === 2 ? blob : null;
  } catch {
    return null;
  }
}

export function hasVault(address: string): boolean {
  return loadVault(address) !== null;
}

export function deleteVault(address: string): void {
  localStorage.removeItem(keyFor(address));
}

// Addresses (lowercased) that currently have an encrypted key stored in THIS browser.
export function listVaultAddresses(): string[] {
  const out: string[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k && k.startsWith(VAULT_PREFIX)) out.push(k.slice(VAULT_PREFIX.length));
  }
  return out;
}
