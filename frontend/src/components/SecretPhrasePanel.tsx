import { useState } from 'react';
import {
  bumpSecretPhraseIndex,
  forgetSecretPhrase,
  getSecretPhrase,
  hasSecretPhrase,
  saveSecretPhrase,
  secretPhraseNextIndex,
} from '../keystore/session';
import { deriveAccount, isValidPhrase, newSecretPhrase, normalizePhrase } from '../keystore/phrase';
import { recoverWalletsFromPhrase } from '../keystore/recovery';
import { listWallets } from '../api/wallets';
import { registerAndVaultKey } from './registerWallet';
import './SecretPhrasePanel.css';

// SecretPhrasePanel — one secret phrase per account that can generate any number of wallets. Generate a new
// phrase (shown once for you to back up) or import an existing one; each derived wallet is registered +
// vaulted exactly like a pasted key, so it trades/sends with no difference. The phrase itself is stored
// encrypted under your session vault key (same as the keys). A stored phrase is higher blast-radius than a
// single key — one leak exposes every wallet derived from it — so the UI says so plainly.

function WordGrid({ phrase }: { phrase: string }) {
  return (
    <div className="phrase__grid">
      {phrase.split(' ').map((w, i) => (
        <div key={i} className="phrase__word">
          <span className="phrase__word-num">{i + 1}</span>
          <span className="phrase__word-text">{w}</span>
        </div>
      ))}
    </div>
  );
}

type Flow = 'idle' | 'generate' | 'import';

export function SecretPhrasePanel({
  token,
  username,
  onDone,
}: {
  token: string;
  username: string;
  onDone: () => void;
}) {
  const [flow, setFlow] = useState<Flow>('idle');
  const [generated, setGenerated] = useState<string | null>(null);
  const [importText, setImportText] = useState('');
  const [ack, setAck] = useState(false);
  const [revealed, setRevealed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [, setTick] = useState(0);
  const rerender = () => setTick((n) => n + 1);

  const hasPhrase = hasSecretPhrase(username);
  const count = secretPhraseNextIndex(username); // how many wallets already derived

  function reset() {
    setFlow('idle');
    setGenerated(null);
    setImportText('');
    setAck(false);
    setError(null);
  }

  // Derive the next wallet from the stored phrase, register + vault it.
  async function deriveNext() {
    const phrase = await getSecretPhrase(username);
    const idx = secretPhraseNextIndex(username);
    const { address, privateKey } = deriveAccount(phrase, idx);
    await registerAndVaultKey(token, address, privateKey, `Phrase wallet ${idx + 1}`);
    bumpSecretPhraseIndex(username);
  }

  function startGenerate() {
    setError(null);
    setGenerated(newSecretPhrase());
    setAck(false);
    setFlow('generate');
  }

  async function confirmGenerate() {
    if (!generated || !ack) return;
    setBusy(true);
    setError(null);
    try {
      await saveSecretPhrase(username, generated);
      await deriveNext();
      reset();
      rerender();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  // Known wallet addresses (lowercased) registered under this account — the targets a phrase scan restores.
  async function knownAddresses(): Promise<Set<string>> {
    const wallets = await listWallets(token);
    return new Set(wallets.map((w) => w.address?.toLowerCase()).filter((a): a is string => !!a));
  }

  async function confirmImport() {
    const norm = normalizePhrase(importText);
    if (!isValidPhrase(norm)) {
      setError('That doesn’t look like a valid 12- or 24-word secret phrase.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await saveSecretPhrase(username, norm);
      // Recovery scan: vault the key for every wallet already registered under this account that this phrase
      // derives (deterministic addresses). If none match — a fresh phrase, or no wallets yet — create the
      // first wallet instead, preserving the old "import & create first wallet" behavior.
      const recovered = await recoverWalletsFromPhrase(username, norm, await knownAddresses());
      if (recovered === 0) await deriveNext();
      reset();
      rerender();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  // Re-scan the stored phrase against the account's wallets and vault any keys missing on this device.
  async function recover() {
    setBusy(true);
    setError(null);
    try {
      const phrase = await getSecretPhrase(username);
      const n = await recoverWalletsFromPhrase(username, phrase, await knownAddresses());
      if (n === 0) setError('No matching wallets found to recover from this phrase.');
      rerender();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function addAnother() {
    setBusy(true);
    setError(null);
    try {
      await deriveNext();
      rerender();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function reveal() {
    setError(null);
    try {
      setRevealed(await getSecretPhrase(username));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  function remove() {
    forgetSecretPhrase(username);
    setRevealed(null);
    rerender();
  }

  // ---- has a stored phrase ----
  if (hasPhrase) {
    return (
      <div className="phrase">
        <div className="phrase__head">
          <h3 className="phrase__heading">Secret phrase</h3>
          <span className="phrase__count">
            {count} wallet{count === 1 ? '' : 's'} derived
          </span>
        </div>
        <p className="phrase__hint">
          Your secret phrase is stored encrypted in this browser. Generate the next wallet from it anytime —
          it derives deterministically, so the same phrase always makes the same wallets.
        </p>
        {error && <div className="phrase__error">{error}</div>}
        <div className="phrase__actions">
          <button className="phrase__primary" onClick={addAnother} disabled={busy}>
            {busy ? 'Deriving…' : `+ Add wallet #${count + 1}`}
          </button>
          <button className="phrase__ghost" onClick={recover} disabled={busy}>
            Recover wallets
          </button>
          {revealed ? (
            <button className="phrase__ghost" onClick={() => setRevealed(null)}>
              Hide phrase
            </button>
          ) : (
            <button className="phrase__ghost" onClick={reveal}>
              Reveal phrase
            </button>
          )}
          <button className="phrase__danger" onClick={remove} disabled={busy}>
            Remove from device
          </button>
        </div>
        {revealed && (
          <div className="phrase__box phrase__box--warn">
            <p className="phrase__warn">
              🔒 Never share these words. Anyone with them controls every wallet derived from this phrase.
            </p>
            <WordGrid phrase={revealed} />
          </div>
        )}
      </div>
    );
  }

  // ---- generate flow ----
  if (flow === 'generate' && generated) {
    return (
      <div className="phrase">
        <h3 className="phrase__heading">Your new secret phrase</h3>
        <div className="phrase__box phrase__box--warn">
          <p className="phrase__warn">
            🔒 Write these 12 words down and store them somewhere safe and private. They’re the ONLY way to
            recover these wallets, they’re never shown again, and anyone who has them controls your funds.
            Never share them with anyone.
          </p>
          <WordGrid phrase={generated} />
        </div>
        {error && <div className="phrase__error">{error}</div>}
        <label className="phrase__ack">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          <span>I’ve written these words down and stored them safely.</span>
        </label>
        <div className="phrase__actions">
          <button className="phrase__primary" onClick={confirmGenerate} disabled={busy || !ack}>
            {busy ? 'Creating…' : 'Create first wallet'}
          </button>
          <button className="phrase__ghost" onClick={reset} disabled={busy}>
            Cancel
          </button>
        </div>
      </div>
    );
  }

  // ---- import flow ----
  if (flow === 'import') {
    return (
      <div className="phrase">
        <h3 className="phrase__heading">Import a secret phrase</h3>
        <p className="phrase__hint">
          Paste your 12- or 24-word phrase. It’s encrypted into this browser and never sent to the server.
        </p>
        <textarea
          className="phrase__input"
          placeholder="word1 word2 word3 …"
          value={importText}
          onChange={(e) => setImportText(e.target.value)}
          rows={3}
          spellCheck={false}
          autoComplete="off"
        />
        {error && <div className="phrase__error">{error}</div>}
        <div className="phrase__actions">
          <button className="phrase__primary" onClick={confirmImport} disabled={busy || !importText.trim()}>
            {busy ? 'Importing…' : 'Import & create first wallet'}
          </button>
          <button className="phrase__ghost" onClick={reset} disabled={busy}>
            Cancel
          </button>
        </div>
      </div>
    );
  }

  // ---- idle (no phrase yet) ----
  return (
    <div className="phrase">
      <h3 className="phrase__heading">Secret phrase</h3>
      <p className="phrase__hint">
        One secret phrase can generate any number of wallets. Generate a new one, or import an existing
        phrase to regenerate its wallets here.
      </p>
      {error && <div className="phrase__error">{error}</div>}
      <div className="phrase__actions">
        <button className="phrase__primary" onClick={startGenerate}>
          Generate a secret phrase
        </button>
        <button
          className="phrase__ghost"
          onClick={() => {
            reset();
            setFlow('import');
          }}
        >
          Import a secret phrase
        </button>
      </div>
    </div>
  );
}
