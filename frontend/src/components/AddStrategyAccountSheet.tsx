import { useEffect, useState } from 'react';
import { addWallet } from '../api/wallets';
import { createSubAccount } from '../api/subAccounts';
import { addressForKey } from '../keystore/hl';
import { deriveAccount } from '../keystore/phrase';
import {
  bumpSecretPhraseIndex,
  getSecretPhrase,
  hasSecretPhrase,
  importOwnerKey,
  secretPhraseNextIndex,
} from '../keystore/session';
import { KEY_RE } from './useOwnerKey';
import { Sheet } from './Sheet';
import './AddStrategyAccountSheet.css';

// AddStrategyAccountSheet — create a new strategy account (a sub_account / "book") and file one wallet into
// it. If the account was created from a secret phrase, you can DERIVE the next wallet from that phrase OR
// import an outside key; if it was created by importing a key, only key-import is offered. Mirrors the origin
// rule the user asked for. The sub_account is made first, then the wallet is added straight into it
// (addWallet takes sub_account_id) and its key vaulted locally — same as any other imported/derived wallet.

type Mode = 'phrase' | 'key';

export function AddStrategyAccountSheet({
  open,
  onClose,
  token,
  username,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  token: string;
  username: string;
  onCreated: () => void;
}) {
  const canPhrase = hasSecretPhrase(username);
  const [mode, setMode] = useState<Mode>(canPhrase ? 'phrase' : 'key');
  const [name, setName] = useState('');
  const [privKey, setPrivKey] = useState('');
  const [ackKey, setAckKey] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setMode(canPhrase ? 'phrase' : 'key');
      setName('');
      setPrivKey('');
      setAckKey(false);
      setError(null);
    }
  }, [open, canPhrase]);

  const keyValid = KEY_RE.test(privKey.trim());
  // Imported keys aren't recoverable from the phrase → require the acknowledgment for the key path.
  const valid = name.trim().length > 0 && (mode === 'phrase' ? canPhrase : keyValid && ackKey);

  async function create() {
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      const sub = await createSubAccount(token, name.trim(), 'strategy');
      const label = `${name.trim()} wallet`;
      if (mode === 'phrase') {
        const phrase = await getSecretPhrase(username);
        const idx = secretPhraseNextIndex(username);
        const { address, privateKey } = deriveAccount(phrase, idx);
        await addWallet(token, { venue: 'hyperliquid', chain: 'arbitrum', address, label, sub_account_id: sub.id });
        await importOwnerKey(address, privateKey);
        bumpSecretPhraseIndex(username);
      } else {
        const key = privKey.trim();
        const address = addressForKey(key);
        await addWallet(token, { venue: 'hyperliquid', chain: 'arbitrum', address, label, sub_account_id: sub.id });
        await importOwnerKey(address, key);
      }
      onCreated();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New portfolio"
      subtitle={canPhrase ? 'Derive its wallet from your phrase, or import a key.' : 'Import a key for its wallet.'}
    >
      <div className="asa">
        {canPhrase && (
          <div className="asa__modes" role="tablist">
            <button
              type="button"
              className={`asa__mode${mode === 'phrase' ? ' is-on' : ''}`}
              onClick={() => setMode('phrase')}
            >
              From phrase
            </button>
            <button
              type="button"
              className={`asa__mode${mode === 'key' ? ' is-on' : ''}`}
              onClick={() => setMode('key')}
            >
              Import key
            </button>
          </div>
        )}

        <label className="asa__field">
          <span className="asa__label">Name</span>
          <input
            className="asa__input"
            type="text"
            placeholder="e.g. momentum bot"
            value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus
          />
        </label>

        {mode === 'key' && (
          <>
            <label className="asa__field">
              <span className="asa__label">Network</span>
              <select className="asa__input asa__select" defaultValue="evm">
                <option value="evm">EVM</option>
                <option value="solana" disabled>Solana (soon)</option>
              </select>
              <span className="asa__hint">One EVM key works on every EVM chain + Hyperliquid.</span>
            </label>
            <label className="asa__field">
              <span className="asa__label">Private key</span>
              <input
                className="asa__input"
                type="password"
                placeholder="0x… (64 hex) — encrypted in this browser, never sent"
                value={privKey}
                onChange={(e) => setPrivKey(e.target.value)}
                spellCheck={false}
                autoComplete="off"
              />
            </label>
            {privKey.trim() && !keyValid && (
              <div className="asa__hint asa__hint--warn">Enter a 0x… private key (64 hex characters).</div>
            )}
            <label className="asa__ack">
              <input type="checkbox" checked={ackKey} onChange={(e) => setAckKey(e.target.checked)} />
              <span>
                I understand this private key is <strong>not</strong> backed up by my secret phrase — I’ll
                keep my own copy of it.
              </span>
            </label>
          </>
        )}

        {mode === 'phrase' && (
          <p className="asa__note">
            A new wallet (#{secretPhraseNextIndex(username) + 1}) is derived from your secret phrase and filed
            under this strategy account.
          </p>
        )}

        {error && <div className="asa__error">{error}</div>}

        <button className="asa__primary" onClick={create} disabled={busy || !valid}>
          {busy ? 'Creating…' : 'Create portfolio'}
        </button>
      </div>
    </Sheet>
  );
}
