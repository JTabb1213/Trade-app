import { useEffect, useState } from 'react';
import { loadSession } from '../api/auth';
import { getSyncEnabled, setSyncEnabled } from '../api/vault';
import { startVaultSync, stopVaultSync } from '../api/vaultSync';
import { listWallets, type Wallet } from '../api/wallets';
import { getOwnerKey, hasOwnerKey } from '../keystore/session';
import { SecretPhrasePanel } from './SecretPhrasePanel';
import { Sheet } from './Sheet';
import './SecuritySheet.css';

// SecuritySheet — the account menu's "Security" tab. Everything key-related in one place: cloud-sync status,
// the secret phrase (reuses SecretPhrasePanel — reveal / derive / generate / import), and per-wallet private
// key reveal. All secrets are decrypted locally from the in-memory vault key (needs an unlocked session);
// nothing here calls the server for a secret. Revealing a key/phrase is gated behind an explicit click and a
// blunt warning, since one leak controls real funds.

export function SecuritySheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const session = loadSession();
  const token = session?.token ?? '';
  const username = session?.username ?? '';
  const offline = session?.offline ?? false;

  const [wallets, setWallets] = useState<Wallet[]>([]);
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [syncOn, setSyncOn] = useState<boolean | null>(null);
  const [syncBusy, setSyncBusy] = useState(false);
  const [confirmOff, setConfirmOff] = useState(false);

  useEffect(() => {
    if (!open || !token || offline) return;
    let stop = false;
    listWallets(token)
      .then((ws) => !stop && setWallets(ws))
      .catch(() => {});
    getSyncEnabled(token)
      .then((r) => !stop && setSyncOn(r.enabled))
      .catch(() => {});
    return () => {
      stop = true;
    };
  }, [open, token, offline]);

  async function applySync(next: boolean) {
    setSyncBusy(true);
    setErr(null);
    try {
      await setSyncEnabled(token, next);
      if (next) await startVaultSync(token, username); // seed the server + start mirroring
      else stopVaultSync(); // stop mirroring locally; the server copy is purged server-side
      setSyncOn(next);
      setConfirmOff(false);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSyncBusy(false);
    }
  }

  // Turning sync OFF removes the encrypted key backup, so it goes through a confirmation; ON is safe.
  function requestToggle() {
    if (syncOn === null || syncBusy) return;
    if (syncOn) setConfirmOff(true);
    else void applySync(true);
  }

  useEffect(() => {
    if (open) {
      setRevealed({});
      setErr(null);
      setConfirmOff(false);
    }
  }, [open]);

  async function reveal(addr: string) {
    setErr(null);
    try {
      const k = await getOwnerKey(addr);
      setRevealed((r) => ({ ...r, [addr]: k }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }
  function hide(addr: string) {
    setRevealed((r) => {
      const next = { ...r };
      delete next[addr];
      return next;
    });
  }

  const keyed = wallets.filter((w) => hasOwnerKey(w.address));

  return (
    <Sheet open={open} onClose={onClose} title="Security">
      {!session || offline ? (
        <p className="sec__msg">Sign in to manage your keys and phrase.</p>
      ) : (
        <div className="sec">
          <section className="sec__block">
            {confirmOff ? (
              <div className="sec__confirm">
                <p className="sec__confirm-title">Turn off cloud sync?</p>
                <p className="sec__confirm-body">
                  We won’t keep a password-protected backup of your private keys. If you lose your private
                  keys or secret phrase and haven’t saved them yourself, you could permanently lose access to
                  your wallets and funds.
                </p>
                {err && <div className="sec__err">{err}</div>}
                <div className="sec__confirm-actions">
                  <button className="sec__danger" onClick={() => void applySync(false)} disabled={syncBusy}>
                    {syncBusy ? '…' : 'Turn off sync'}
                  </button>
                  <button className="sec__cancel" onClick={() => setConfirmOff(false)} disabled={syncBusy}>
                    Cancel
                  </button>
                </div>
              </div>
            ) : (
              <div className="sec__row">
                <div className="sec__row-main">
                  <h4 className="sec__h sec__h--tight">Cloud sync</h4>
                  <p className="sec__note">
                    Back up your encrypted keys to the server so you can restore them by signing in on another
                    device. Only ciphertext ever leaves this browser. Turning it off deletes the server copy.
                  </p>
                </div>
                <button
                  className={`sec__switch${syncOn ? ' is-on' : ''}`}
                  onClick={requestToggle}
                  disabled={syncOn === null || syncBusy}
                  role="switch"
                  aria-checked={!!syncOn}
                  aria-label="Cloud sync"
                />
              </div>
            )}
          </section>

          <section className="sec__block">
            <SecretPhrasePanel token={token} username={username} onDone={() => {}} />
          </section>

          <section className="sec__block">
            <h4 className="sec__h">Private keys</h4>
            {err && <div className="sec__err">{err}</div>}
            {keyed.length === 0 ? (
              <p className="sec__note">No signing keys are stored in this browser.</p>
            ) : (
              <div className="sec__keys">
                {keyed.map((w) => (
                  <div className="sec__key" key={w.id}>
                    <div className="sec__key-top">
                      <span className="sec__key-name">{w.label || 'Wallet'}</span>
                      {revealed[w.address] ? (
                        <button className="sec__ghost" onClick={() => hide(w.address)}>Hide</button>
                      ) : (
                        <button className="sec__ghost" onClick={() => reveal(w.address)}>Reveal</button>
                      )}
                    </div>
                    {revealed[w.address] && (
                      <>
                        <p className="sec__warn">🔒 Never share this key — it fully controls this wallet.</p>
                        <code className="sec__keyval">{revealed[w.address]}</code>
                      </>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </Sheet>
  );
}
