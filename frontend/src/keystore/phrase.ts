// phrase.ts — BIP-39/BIP-32 secret-phrase support via viem. A secret phrase (12 or 24 words) is the ROOT
// of a whole tree of wallets: index 0, 1, 2, … each derive deterministically down the standard Ethereum
// path m/44'/60'/0'/0/{index}. So one phrase can generate any number of wallets, and re-importing the same
// phrase regenerates the exact same addresses. (All EVM here — Hyperliquid/Arbitrum — so every derived
// wallet is the same network, differing only by index. Other networks would use different path segments;
// not needed until a non-EVM venue exists.) Imported single keys have NO phrase and can't be regenerated.

import { english, generateMnemonic, mnemonicToAccount } from 'viem/accounts';
import { toHex } from 'viem';

// Normalize to the canonical BIP-39 form (lowercase, single-spaced) so storage + derivation always match.
function normalize(phrase: string): string {
  return phrase.trim().toLowerCase().replace(/\s+/g, ' ');
}

// A fresh random 12-word secret phrase.
export function newSecretPhrase(): string {
  return generateMnemonic(english);
}

// Valid BIP-39 phrase (right word count + checksum)? viem throws on a bad checksum, which we catch.
export function isValidPhrase(phrase: string): boolean {
  const words = normalize(phrase).split(' ');
  if (words.length !== 12 && words.length !== 24) return false;
  try {
    mnemonicToAccount(normalize(phrase), { addressIndex: 0 });
    return true;
  } catch {
    return false;
  }
}

export { normalize as normalizePhrase };

// Derive the wallet at `index`: its public address + private key (0x-hex), ready to register + vault.
export function deriveAccount(phrase: string, index: number): { address: string; privateKey: string } {
  const account = mnemonicToAccount(normalize(phrase), { addressIndex: index });
  const hd = account.getHdKey();
  if (!hd.privateKey) throw new Error('could not derive the private key from the secret phrase');
  return { address: account.address, privateKey: toHex(hd.privateKey) };
}
