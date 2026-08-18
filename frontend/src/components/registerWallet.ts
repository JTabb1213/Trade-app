import { addWallet } from '../api/wallets';
import { importOwnerKey } from '../keystore/session';

// registerAndVaultKey — the shared "make a wallet fully usable" step: register its public address on the
// server (idempotent — a re-import of an address already saved just re-vaults the key) and vault its
// private key locally under the session vault key. Used by both single-key import and secret-phrase
// derivation, so they stay in lockstep.
export async function registerAndVaultKey(
  token: string,
  address: string,
  privateKey: string,
  label?: string
): Promise<void> {
  try {
    await addWallet(token, { venue: 'hyperliquid', chain: 'arbitrum', address, label: label || undefined });
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    if (!msg.includes('already exists')) throw e;
  }
  await importOwnerKey(address, privateKey);
}
