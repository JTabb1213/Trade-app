// auth.ts — zero-knowledge signup/login. Your ONE master password is turned, in the browser, into a vault
// key (kept in memory, decrypts your owner keys) and an auth hash (sent to prove login). The server never
// sees the password or the vault key — see keystore/masterKey.ts. Backend: routes/auth.py.
//
// LOCAL CACHES (all NON-secret, so safe in localStorage): the per-account KDF salt and the wallet list.
// Caching the salt means (1) login skips the /auth/prelogin round-trip once you've logged in on this
// browser, and (2) if the server is unreachable, we can still derive the vault key locally and unlock your
// keys — an OFFLINE session (no token) where the direct-to-Hyperliquid actions still work. The session
// (token + username) is otherwise in memory only, so a reload re-locks the vault (you log in again).
import { ApiError, apiPost } from './client';
import { DEFAULT_KDF_ITERATIONS, deriveVaultKeyAndAuth, newKdfSalt } from '../keystore/masterKey';
import {
  clearVaultKey,
  getOwnerKey,
  getSecretPhrase,
  hasOwnerKey,
  hasSecretPhrase,
  setVaultKey,
} from '../keystore/session';
import { startVaultSync, stopVaultSync } from './vaultSync';
import type { Wallet } from './wallets';

export type Session = { token: string; username: string; offline: boolean };
type Prelogin = { kdf_salt: string; kdf_iterations: number };

const USERNAME_KEY = 'aa_username';
const SALT_PREFIX = 'aa_salt_';
const WALLETS_PREFIX = 'aa_wallets_';
const ACCOUNTS_KEY = 'aa_accounts'; // known usernames on this device — powers the account switcher
const ADD_ACCOUNT_FLAG = 'aa_add_account'; // sessionStorage: force the login screen after an "add account"

let session: Session | null = null;

// ---- multi-account (device-local registry) ------------------------------------------------------------
export function knownAccounts(): string[] {
  try {
    const raw = localStorage.getItem(ACCOUNTS_KEY);
    const arr = raw ? (JSON.parse(raw) as unknown) : [];
    return Array.isArray(arr) ? arr.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

function rememberAccount(username: string): void {
  const list = knownAccounts();
  if (!list.some((u) => u.toLowerCase() === username.toLowerCase())) {
    localStorage.setItem(ACCOUNTS_KEY, JSON.stringify([...list, username]));
  }
}

// Switch to a known account: greet it on the next load (it re-authenticates via Unlock/Login). The caller
// reloads the page after this so every tab re-reads a clean session for the chosen account.
export function switchToAccount(username: string): void {
  localStorage.setItem(USERNAME_KEY, username);
  clearSession();
}

// Force the full login screen (not the returning-user "unlock") on the next load. Used by "Add account" AND
// by logout — an explicit logout should land you on sign-in, not the one-tap unlock (which reads as "still
// logged in"). The local vault is left intact, so signing back in as the same user is still quick.
export function forceLoginNext(): void {
  sessionStorage.setItem(ADD_ACCOUNT_FLAG, '1');
}

// Start adding a NEW account: force the full sign-in / create-account screen on the next load.
export function beginAddAccount(): void {
  forceLoginNext();
  clearSession();
}

// AuthGate calls this once on mount; true = show the login screen rather than the unlock screen.
export function consumeAddAccountFlag(): boolean {
  const v = sessionStorage.getItem(ADD_ACCOUNT_FLAG);
  if (v) sessionStorage.removeItem(ADD_ACCOUNT_FLAG);
  return v === '1';
}

// Finish an online login/signup: hold the vault key and turn on cross-device sync (best-effort — a sync
// failure never blocks getting you in). Returns the online session.
async function finishOnline(
  username: string,
  vaultKey: CryptoKey,
  res: { token: string; username: string }
): Promise<Session> {
  setVaultKey(vaultKey);
  try {
    await startVaultSync(res.token, username);
  } catch {
    /* sync is best-effort; the local vault still works */
  }
  return { token: res.token, username: res.username, offline: false };
}

// ---- local caches (salt is public; wallet list is public addresses + labels) --------------------------
function getCachedSalt(username: string): Prelogin | null {
  const raw = localStorage.getItem(SALT_PREFIX + username.toLowerCase());
  if (!raw) return null;
  try {
    return JSON.parse(raw) as Prelogin;
  } catch {
    return null;
  }
}

function cacheSalt(username: string, pre: Prelogin): void {
  localStorage.setItem(SALT_PREFIX + username.toLowerCase(), JSON.stringify(pre));
}

export function getCachedWallets(username: string): Wallet[] {
  const raw = localStorage.getItem(WALLETS_PREFIX + username.toLowerCase());
  if (!raw) return [];
  try {
    return JSON.parse(raw) as Wallet[];
  } catch {
    return [];
  }
}

export function cacheWallets(username: string, wallets: Wallet[]): void {
  localStorage.setItem(WALLETS_PREFIX + username.toLowerCase(), JSON.stringify(wallets));
}

// The HTTP status of a failed request, or null if we never reached the server (a connectivity/server-down
// failure) — which is what distinguishes "wrong password" (401) from "offline" (null).
function statusOf(e: unknown): number | null {
  if (e instanceof ApiError) return e.status;
  const m = e instanceof Error ? e.message : String(e);
  const match = m.match(/-> (\d{3}):/); // legacy fallback
  return match ? Number(match[1]) : null;
}

async function fetchSalt(username: string): Promise<Prelogin> {
  const pre = await apiPost<Prelogin>('/auth/prelogin', { username });
  cacheSalt(username, pre);
  return pre;
}

export async function signup(username: string, password: string): Promise<Session> {
  const kdf_salt = newKdfSalt();
  const kdf_iterations = DEFAULT_KDF_ITERATIONS;
  const { vaultKey, authHash } = await deriveVaultKeyAndAuth(password, kdf_salt, kdf_iterations);
  const res = await apiPost<{ token: string; username: string }>('/auth/signup', {
    username,
    auth_hash: authHash,
    kdf_salt,
    kdf_iterations,
  });
  cacheSalt(username, { kdf_salt, kdf_iterations });
  return finishOnline(username, vaultKey, res);
}

export async function login(username: string, password: string): Promise<Session> {
  // Use the cached salt when we have one (skips a round-trip); otherwise fetch it from the server.
  let pre = getCachedSalt(username);
  if (!pre) pre = await fetchSalt(username); // if the server is down AND nothing cached, this throws
  const derived = await deriveVaultKeyAndAuth(password, pre.kdf_salt, pre.kdf_iterations);

  try {
    const res = await apiPost<{ token: string; username: string }>('/auth/login', {
      username,
      auth_hash: derived.authHash,
    });
    return finishOnline(username, derived.vaultKey, res);
  } catch (e) {
    const status = statusOf(e);
    if (status === 401) {
      // Wrong password OR the cached salt is stale (rotated). Re-fetch the salt and retry ONCE with it.
      const fresh = await fetchSalt(username); // network; may throw if the server is down
      if (fresh.kdf_salt === pre.kdf_salt && fresh.kdf_iterations === pre.kdf_iterations) {
        throw new Error('invalid username or password'); // salt was already current → the password is wrong
      }
      const d2 = await deriveVaultKeyAndAuth(password, fresh.kdf_salt, fresh.kdf_iterations);
      const res = await apiPost<{ token: string; username: string }>('/auth/login', {
        username,
        auth_hash: d2.authHash,
      });
      return finishOnline(username, d2.vaultKey, res);
    }
    // No HTTP status == the server is unreachable. Fall back to an OFFLINE session if we can derive locally.
    if (status === null && getCachedSalt(username)) {
      await enterOffline(username, derived.vaultKey);
      return { token: '', username, offline: true };
    }
    throw e;
  }
}

// Hold the vault key for an offline session, first verifying the password against a locally-vaulted secret
// (an owner key, or failing that the secret phrase) so a typo doesn't silently enter a broken session.
// Throws on a CONFIRMED wrong password. If this device has nothing locally decryptable to test against, we
// genuinely cannot tell a right password from a wrong one offline — any password derives SOME vault key, so
// "no error" would otherwise read as "verified" when it wasn't. Throw an honest, distinct message instead of
// entering silently (L2): the caller (LoginPanel/UnlockPanel) already renders `err.message` directly, so this
// surfaces without further wiring. Exposure either way is minimal (offline mode shows only cached public
// data; nothing sensitive lives behind an unverified vault key when there's nothing vaulted to decrypt) —
// this is about not implying a verification that didn't happen, not closing a real security gap.
async function enterOffline(username: string, vaultKey: CryptoKey): Promise<void> {
  setVaultKey(vaultKey);
  const walletCheck = getCachedWallets(username).find((w) => hasOwnerKey(w.address));
  if (walletCheck) {
    try {
      await getOwnerKey(walletCheck.address); // AES-GCM decrypt — throws if the vault key (password) is wrong
      return;
    } catch {
      clearVaultKey();
      throw new Error('invalid password — could not unlock your stored keys (offline)');
    }
  }
  if (hasSecretPhrase(username)) {
    try {
      await getSecretPhrase(username);
      return;
    } catch {
      clearVaultKey();
      throw new Error('invalid password — could not unlock your stored secret phrase (offline)');
    }
  }
  clearVaultKey();
  throw new Error(
    "can't verify your password offline — nothing is stored in this browser to check it against"
  );
}

export function logout(token: string): Promise<{ ok: boolean }> {
  if (!token) return Promise.resolve({ ok: true }); // an offline session had no server token
  return apiPost<{ ok: boolean }>('/auth/logout', undefined, token);
}

export function saveSession(s: Session): void {
  session = s;
  localStorage.setItem(USERNAME_KEY, s.username);
  rememberAccount(s.username); // add to the device's account switcher list
}

export function clearSession(): void {
  session = null;
  stopVaultSync(); // stop mirroring changes to the server
  clearVaultKey(); // drop the in-memory vault key on logout
}

// Memory-only: null after a reload, which is the intended "reload locks the vault" behavior.
export function loadSession(): Session | null {
  return session;
}

// Last-used username, for prefilling the login form after a reload.
export function lastUsername(): string {
  return localStorage.getItem(USERNAME_KEY) ?? '';
}

// Is this a RETURNING user we should greet with an "unlock" screen (we know who you are + you have a vault
// on this device) rather than a full "sign in / create account"? A reload wipes the in-memory vault key, so
// unlocking just re-enters the master password (which re-derives the key AND re-establishes the session —
// see UnlockPanel). Signalled by a cached wallet list or a stored secret phrase for the last-used username.
export function canUnlock(): boolean {
  const u = lastUsername();
  if (!u) return false;
  return getCachedWallets(u).length > 0 || hasSecretPhrase(u);
}
