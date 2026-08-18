// session.ts — the in-memory VAULT KEY for the logged-in session + all reads/writes of the encrypted vault
// (owner keys and the secret phrase). Set the vault key once at login (masterKey.ts derives it from your one
// password); it decrypts everything on demand and is wiped on logout / tab close. A reload drops it, so you
// re-enter your password (a fresh login) to rebuild it — the vault "locks" on reload.
//
// SYNC: every vault mutation also fires an optional sync hook (name, value|null) so the app can mirror the
// ENCRYPTED items to the server for cross-device sync (api/vaultSync.ts). Downloaded items are applied with
// the hook suppressed so they aren't echoed straight back up. The server only ever sees ciphertext.

import { decryptWithKey, encryptWithKey } from './vault';
import { VAULT_PREFIX, deleteVault, hasVault, listVaultAddresses, loadVault, saveVault } from './store';

let vaultKey: CryptoKey | null = null;

// ---- sync hook -----------------------------------------------------------------------------------------
type SyncHook = (name: string, value: string | null) => void;
let syncHook: SyncHook | null = null;
let suppressSync = false;

export function setVaultSyncHook(fn: SyncHook | null): void {
  syncHook = fn;
}

function fireSync(name: string, value: string | null): void {
  if (!suppressSync && syncHook) syncHook(name, value);
}

// ---- vault key -----------------------------------------------------------------------------------------
export function setVaultKey(key: CryptoKey): void {
  vaultKey = key;
}

export function clearVaultKey(): void {
  vaultKey = null;
}

export function hasVaultKey(): boolean {
  return vaultKey !== null;
}

// ---- owner keys ----------------------------------------------------------------------------------------
export function hasOwnerKey(address: string): boolean {
  return hasVault(address);
}

export async function importOwnerKey(address: string, ownerKey: string): Promise<void> {
  if (!vaultKey) throw new Error('log in first — the vault is locked');
  const blob = await encryptWithKey(vaultKey, ownerKey.trim());
  saveVault(address, blob);
  fireSync('key:' + address.toLowerCase(), JSON.stringify(blob));
}

export async function getOwnerKey(address: string): Promise<string> {
  if (!vaultKey) throw new Error('your session is locked — please log in again');
  const blob = loadVault(address);
  if (!blob) throw new Error('no key stored in this browser for this wallet');
  return decryptWithKey(vaultKey, blob);
}

export function forgetOwnerKey(address: string): void {
  deleteVault(address);
  fireSync('key:' + address.toLowerCase(), null);
}

// ---- secret phrase (one per account, per browser) -----------------------------------------------------
const PHRASE_PREFIX = 'aa_phrase_';
const PHRASE_IDX_PREFIX = 'aa_phrase_idx_';

function phraseKey(username: string): string {
  return PHRASE_PREFIX + username.toLowerCase();
}
function phraseIdxKey(username: string): string {
  return PHRASE_IDX_PREFIX + username.toLowerCase();
}

export function hasSecretPhrase(username: string): boolean {
  return localStorage.getItem(phraseKey(username)) !== null;
}

export async function saveSecretPhrase(username: string, phrase: string): Promise<void> {
  if (!vaultKey) throw new Error('log in first — the vault is locked');
  const json = JSON.stringify(await encryptWithKey(vaultKey, phrase));
  localStorage.setItem(phraseKey(username), json);
  fireSync('phrase', json);
  if (localStorage.getItem(phraseIdxKey(username)) === null) {
    localStorage.setItem(phraseIdxKey(username), '0');
    fireSync('phrase_index', '0');
  }
}

export async function getSecretPhrase(username: string): Promise<string> {
  if (!vaultKey) throw new Error('your session is locked — please log in again');
  const raw = localStorage.getItem(phraseKey(username));
  if (!raw) throw new Error('no secret phrase stored in this browser');
  return decryptWithKey(vaultKey, JSON.parse(raw));
}

export function secretPhraseNextIndex(username: string): number {
  const v = localStorage.getItem(phraseIdxKey(username));
  return v ? Number(v) : 0;
}

export function bumpSecretPhraseIndex(username: string): void {
  const next = String(secretPhraseNextIndex(username) + 1);
  localStorage.setItem(phraseIdxKey(username), next);
  fireSync('phrase_index', next);
}

// Set the next-derive index outright (used by recovery: after scanning a re-imported phrase against the
// account's known wallets, point future derivations past the highest index actually in use).
export function setSecretPhraseIndex(username: string, index: number): void {
  const v = String(Math.max(0, Math.floor(index)));
  localStorage.setItem(phraseIdxKey(username), v);
  fireSync('phrase_index', v);
}

export function forgetSecretPhrase(username: string): void {
  localStorage.removeItem(phraseKey(username));
  localStorage.removeItem(phraseIdxKey(username));
  fireSync('phrase', null);
  fireSync('phrase_index', null);
}

// ---- sync helpers --------------------------------------------------------------------------------------
// Map a sync item name to its localStorage key (owner keys are global by address; phrase items per-username).
function syncNameToLsKey(name: string, username: string): string | null {
  if (name.startsWith('key:')) return VAULT_PREFIX + name.slice(4);
  if (name === 'phrase') return phraseKey(username);
  if (name === 'phrase_index') return phraseIdxKey(username);
  return null;
}

// Write server-synced items into localStorage WITHOUT re-firing the hook (so we don't echo them back up).
export function applySyncedItems(username: string, items: { name: string; value: string }[]): void {
  suppressSync = true;
  try {
    for (const it of items) {
      const k = syncNameToLsKey(it.name, username);
      if (k) localStorage.setItem(k, it.value);
    }
  } finally {
    suppressSync = false;
  }
}

// All local vault items as (name, value) sync pairs — used to seed the server with anything imported before
// sync existed (union merge on login).
export function localVaultItems(username: string): { name: string; value: string }[] {
  const out: { name: string; value: string }[] = [];
  for (const addr of listVaultAddresses()) {
    const raw = localStorage.getItem(VAULT_PREFIX + addr);
    if (raw) out.push({ name: 'key:' + addr, value: raw });
  }
  const phrase = localStorage.getItem(phraseKey(username));
  if (phrase) out.push({ name: 'phrase', value: phrase });
  const idx = localStorage.getItem(phraseIdxKey(username));
  if (idx) out.push({ name: 'phrase_index', value: idx });
  return out;
}

// Best-effort wipe on tab close (memory is gone anyway, but be explicit).
if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', clearVaultKey);
}
