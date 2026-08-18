import { useState } from 'react';
import { getOwnerKey, hasOwnerKey, importOwnerKey, forgetOwnerKey } from '../keystore/session';
import { addressForKey } from '../keystore/hl';

// useOwnerKey — the state + logic behind the shared owner-key flow. With the one-password vault key held for
// the whole session (keystore/session.ts), there's no per-wallet password anymore: unlocking is automatic
// once you're logged in. The ONLY per-wallet step is a one-time IMPORT — paste the owner key once and it's
// encrypted into this browser under your vault key. After that, signing just decrypts it, no prompt.
// Consumers render <OwnerKeyFields> and call ctl.ensureUnlocked() in their submit handler to get the key.

export const KEY_RE = /^(0x)?[0-9a-fA-F]{64}$/;

export type OwnerKeyController = {
  address: string;
  ownerKey: string;
  setOwnerKey: (s: string) => void;
  hasKey: boolean; // owner key already stored (encrypted) in this browser for this wallet
  ready: boolean; // enough to proceed: already stored, or a valid key pasted to import
  ensureUnlocked: () => Promise<string>; // decrypt the stored key, or import the pasted one; returns the key
  forget: () => void;
  clearInputs: () => void;
};

export function useOwnerKey(address: string): OwnerKeyController {
  const [ownerKey, setOwnerKey] = useState('');
  const [, setTick] = useState(0); // re-read the non-reactive keystore after forget()
  const rerender = () => setTick((n) => n + 1);

  // Reset the (import) input synchronously when the wallet changes — this hook is shared at the page level,
  // so `address` can change under the same instance when the user switches wallets.
  const [trackedAddress, setTrackedAddress] = useState(address);
  if (address !== trackedAddress) {
    setTrackedAddress(address);
    setOwnerKey('');
  }

  const hasKey = hasOwnerKey(address);
  const ownerKeyValid = KEY_RE.test(ownerKey.trim());
  const ready = hasKey || ownerKeyValid;

  async function ensureUnlocked(): Promise<string> {
    if (hasKey) return getOwnerKey(address); // decrypt with the session vault key
    // First time on this device: prove the pasted key controls this wallet, then encrypt + store it.
    const derived = addressForKey(ownerKey.trim());
    if (derived.toLowerCase() !== address.toLowerCase()) {
      throw new Error(`that key controls ${derived}, not this wallet (${address})`);
    }
    const secret = ownerKey.trim();
    await importOwnerKey(address, secret);
    return secret;
  }

  function forget() {
    forgetOwnerKey(address);
    setOwnerKey('');
    rerender();
  }

  function clearInputs() {
    setOwnerKey('');
  }

  return { address, ownerKey, setOwnerKey, hasKey, ready, ensureUnlocked, forget, clearInputs };
}
