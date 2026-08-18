import { useState } from 'react';
import { listWallets } from '../api/wallets';
import { addressForKey } from '../keystore/hl';
import { deriveAccount, isValidPhrase, newSecretPhrase, normalizePhrase } from '../keystore/phrase';
import {
  bumpSecretPhraseIndex,
  getSecretPhrase,
  saveSecretPhrase,
  secretPhraseNextIndex,
} from '../keystore/session';
import { recoverWalletsFromPhrase } from '../keystore/recovery';
import { registerAndVaultKey } from './registerWallet';
import { KEY_RE } from './useOwnerKey';
import './PortfolioOnboard.css';

// PortfolioOnboard — first-run setup shown on the Home when the account has no portfolios yet. Creating a
// portfolio = adding your first wallet: the backend makes the portfolio (sub_account) on demand together with
// that wallet, so there's never an empty one. Three ways in: generate a secret phrase (recommended —
// recoverable), import an existing phrase (recovers its wallets), or import a single private key. All three
// go through registerAndVaultKey with no book specified, so the create-on-demand path files them into a fresh
// first portfolio. The owner key / phrase is vaulted encrypted in this browser, never sent to the server.

type Step = 'choose' | 'generate' | 'importPhrase' | 'importKey';

function WordGrid({ phrase }: { phrase: string }) {
  return (
    <div className="onb__grid">
      {phrase.split(' ').map((w, i) => (
        <div key={i} className="onb__word">
          <span className="onb__word-n">{i + 1}</span>
          <span className="onb__word-t">{w}</span>
        </div>
      ))}
    </div>
  );
}

export function PortfolioOnboard({
  token,
  username,
  onDone,
}: {
  token: string;
  username: string;
  onDone: () => void;
}) {
  const [step, setStep] = useState<Step>('choose');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [generated, setGenerated] = useState<string | null>(null);
  const [ackGen, setAckGen] = useState(false);
  const [phraseText, setPhraseText] = useState('');
  const [privKey, setPrivKey] = useState('');
  const [ackKey, setAckKey] = useState(false);

  function back() {
    setStep('choose');
    setError(null);
    setGenerated(null);
    setAckGen(false);
    setPhraseText('');
    setPrivKey('');
    setAckKey(false);
  }

  // Derive the next wallet from the stored phrase (index 0 for a fresh phrase), register + vault it. The
  // backend files it into a first portfolio it creates on demand.
  async function deriveNext() {
    const phrase = await getSecretPhrase(username);
    const idx = secretPhraseNextIndex(username);
    const { address, privateKey } = deriveAccount(phrase, idx);
    await registerAndVaultKey(token, address, privateKey, `Wallet ${idx + 1}`);
    bumpSecretPhraseIndex(username);
  }

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const createGenerated = () =>
    run(async () => {
      if (!generated) return;
      await saveSecretPhrase(username, generated);
      await deriveNext();
    });

  const createFromPhrase = () =>
    run(async () => {
      const norm = normalizePhrase(phraseText);
      if (!isValidPhrase(norm)) throw new Error('That doesn’t look like a valid 12- or 24-word secret phrase.');
      await saveSecretPhrase(username, norm);
      // Recover any wallets this phrase already made under the account; if none (a fresh phrase), make the first.
      const known = new Set(
        (await listWallets(token)).map((w) => w.address?.toLowerCase()).filter((a): a is string => !!a),
      );
      const recovered = await recoverWalletsFromPhrase(username, norm, known);
      if (recovered === 0) await deriveNext();
    });

  const createFromKey = () =>
    run(async () => {
      const key = privKey.trim();
      const address = addressForKey(key);
      await registerAndVaultKey(token, address, key, 'Imported wallet');
    });

  if (step === 'generate' && generated) {
    return (
      <div className="onb onb--flow">
        <h3 className="onb__title">Your secret phrase</h3>
        <p className="onb__warn">
          🔒 Write these 12 words down and store them somewhere safe and private. They’re the ONLY way to
          recover this portfolio, they’re never shown again, and anyone with them controls your funds.
        </p>
        <WordGrid phrase={generated} />
        {error && <div className="onb__error">{error}</div>}
        <label className="onb__ack">
          <input type="checkbox" checked={ackGen} onChange={(e) => setAckGen(e.target.checked)} />
          <span>I’ve written these words down and stored them safely.</span>
        </label>
        <div className="onb__row">
          <button className="onb__primary" onClick={createGenerated} disabled={busy || !ackGen}>
            {busy ? 'Creating…' : 'Create portfolio'}
          </button>
          <button className="onb__ghost" onClick={back} disabled={busy}>
            Back
          </button>
        </div>
      </div>
    );
  }

  if (step === 'importPhrase') {
    return (
      <div className="onb onb--flow">
        <h3 className="onb__title">Import a secret phrase</h3>
        <p className="onb__sub">
          Paste your 12- or 24-word phrase. It’s encrypted into this browser and never sent to the server —
          any wallets it already made are recovered automatically.
        </p>
        <textarea
          className="onb__textarea"
          placeholder="word1 word2 word3 …"
          value={phraseText}
          onChange={(e) => setPhraseText(e.target.value)}
          rows={3}
          spellCheck={false}
          autoComplete="off"
        />
        {error && <div className="onb__error">{error}</div>}
        <div className="onb__row">
          <button className="onb__primary" onClick={createFromPhrase} disabled={busy || !phraseText.trim()}>
            {busy ? 'Importing…' : 'Create portfolio'}
          </button>
          <button className="onb__ghost" onClick={back} disabled={busy}>
            Back
          </button>
        </div>
      </div>
    );
  }

  if (step === 'importKey') {
    const keyValid = KEY_RE.test(privKey.trim());
    return (
      <div className="onb onb--flow">
        <h3 className="onb__title">Import a private key</h3>
        <p className="onb__sub">
          Paste a private key for a single wallet. It’s encrypted in this browser and never sent to the server.
        </p>
        <input
          className="onb__input"
          type="password"
          placeholder="0x… (64 hex)"
          value={privKey}
          onChange={(e) => setPrivKey(e.target.value)}
          spellCheck={false}
          autoComplete="off"
        />
        {privKey.trim() && !keyValid && (
          <div className="onb__hint">Enter a 0x… private key (64 hex characters).</div>
        )}
        <label className="onb__ack">
          <input type="checkbox" checked={ackKey} onChange={(e) => setAckKey(e.target.checked)} />
          <span>
            I understand this key is <strong>not</strong> backed up by a secret phrase — I’ll keep my own copy.
          </span>
        </label>
        {error && <div className="onb__error">{error}</div>}
        <div className="onb__row">
          <button className="onb__primary" onClick={createFromKey} disabled={busy || !keyValid || !ackKey}>
            {busy ? 'Importing…' : 'Create portfolio'}
          </button>
          <button className="onb__ghost" onClick={back} disabled={busy}>
            Back
          </button>
        </div>
      </div>
    );
  }

  // choose
  return (
    <div className="onb">
      <div className="onb__title">Set up your portfolio</div>
      <p className="onb__sub">
        A portfolio holds your wallet and its cash, coins, and perps. Create one to get started.
      </p>
      <div className="onb__methods">
        <button
          className="onb__method"
          onClick={() => {
            setError(null);
            setGenerated(newSecretPhrase());
            setAckGen(false);
            setStep('generate');
          }}
        >
          <span className="onb__method-t">Generate a secret phrase</span>
          <span className="onb__method-d">Recommended — recoverable, and can make more wallets later.</span>
        </button>
        <button className="onb__method" onClick={() => { setError(null); setStep('importPhrase'); }}>
          <span className="onb__method-t">Import a secret phrase</span>
          <span className="onb__method-d">Bring an existing phrase — its wallets are recovered here.</span>
        </button>
        <button className="onb__method" onClick={() => { setError(null); setStep('importKey'); }}>
          <span className="onb__method-t">Import a private key</span>
          <span className="onb__method-d">A single wallet, not backed up by a secret phrase.</span>
        </button>
      </div>
      {error && <div className="onb__error">{error}</div>}
    </div>
  );
}
