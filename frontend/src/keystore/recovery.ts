// recovery.ts — restore a phrase's wallets on a device that has the phrase but not the keys. Because a
// secret phrase deterministically derives the SAME addresses every time (index 0,1,2,… on the standard path),
// and the server already knows every address registered under the account, we can "scan": derive index after
// index and, for each derived address that matches a known wallet, vault its private key locally. The scan
// stops after GAP_LIMIT consecutive indices that DON'T match — the BIP-44 gap-limit convention (a run of
// unused addresses means there's nothing more to find). No key or address is ever sent to the server; this
// is pure local derivation + local vaulting against the address list the server already has.

import { deriveAccount } from './phrase';
import { importOwnerKey, setSecretPhraseIndex } from './session';

const GAP_LIMIT = 20; // stop after this many consecutive non-matching indices (BIP-44 convention)
const MAX_SCAN = 500; // hard ceiling, so a huge/garbage known-set can never loop forever

// Vault the key for every already-registered wallet this phrase derives. `knownAddresses` must be LOWERCASED.
// Returns how many wallets were recovered. Also advances the next-derive index past the highest one in use so
// a later "Add wallet" continues correctly.
export async function recoverWalletsFromPhrase(
  username: string,
  phrase: string,
  knownAddresses: Set<string>,
): Promise<number> {
  let index = 0;
  let gap = 0;
  let recovered = 0;
  let highestUsed = -1;

  while (gap < GAP_LIMIT && index < MAX_SCAN) {
    const { address, privateKey } = deriveAccount(phrase, index);
    if (knownAddresses.has(address.toLowerCase())) {
      await importOwnerKey(address, privateKey); // encrypt + store locally (synced up if sync is on)
      recovered++;
      highestUsed = index;
      gap = 0;
    } else {
      gap++;
    }
    index++;
  }

  setSecretPhraseIndex(username, highestUsed + 1);
  return recovered;
}
