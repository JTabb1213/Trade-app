// vaultSync.ts — turns cross-device sync on for a logged-in session. On login: download the server's
// encrypted vault into localStorage, seed the server with any purely-local items (keys imported before sync
// existed — a union merge), then register a hook so every later vault change mirrors up automatically.
// Everything moved is CIPHERTEXT the server can't read. Best-effort: a network failure just leaves this
// device working from its local vault. If the account has sync disabled, the server returns an empty list
// and ignores pushes, so this all quietly no-ops.
import { deleteVaultItem, pullVault, pushVaultItem } from './vault';
import { applySyncedItems, localVaultItems, setVaultSyncHook } from '../keystore/session';

export async function startVaultSync(token: string, username: string): Promise<void> {
  const items = await pullVault(token);
  applySyncedItems(username, items);

  const serverNames = new Set(items.map((i) => i.name));
  for (const it of localVaultItems(username)) {
    if (!serverNames.has(it.name)) void pushVaultItem(token, it.name, it.value).catch(() => {});
  }

  setVaultSyncHook((name, value) => {
    if (value === null) void deleteVaultItem(token, name).catch(() => {});
    else void pushVaultItem(token, name, value).catch(() => {});
  });
}

export function stopVaultSync(): void {
  setVaultSyncHook(null);
}
