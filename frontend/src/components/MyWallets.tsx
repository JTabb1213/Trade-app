import { useCallback, useEffect, useState } from 'react';
import { cacheWallets, clearSession, getCachedWallets, loadSession } from '../api/auth';
import { ApiError } from '../api/client';
import { KEY_RE, useOwnerKey } from './useOwnerKey';
import { addWallet, deleteWallet, listWallets, type Wallet } from '../api/wallets';
import { addressForKey } from '../keystore/hl';
import { forgetOwnerKey, hasOwnerKey } from '../keystore/session';
import { registerAndVaultKey } from './registerWallet';
import { AuthGate } from './AuthGate';
import { TradeToggle } from './TradeToggle';
import { Sheet } from './Sheet';
import './MyWallets.css';

// MyWallets — the wallet MANAGER, now surfaced from the profile menu (not a nav tab). Sign in with your
// master password, IMPORT a wallet (paste its key once; it derives the address, registers it, and vaults the
// encrypted key in this browser), see your wallets with their full address, enable/disable trading, and
// remove. Money movement (Deposit / Send / Withdraw / Fund) lives on the Home domain TILES now, so this is
// purely identity + key management — it never shows balances or moves funds. Only the ADDRESS is ever shown
// (a public identifier); the owner key stays encrypted in the browser vault and is never displayed.

const ADDRESS_RE = /^0x[0-9a-fA-F]{40}$/;

function shortAddr(a: string): string {
  return a.length > 12 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a;
}

export function MyWallets() {
  const [session, setSession] = useState(() => loadSession());
  if (!session) {
    return (
      <div className="mywallets">
        <AuthGate onAuthenticated={setSession} />
      </div>
    );
  }
  return (
    <MyWalletsInner
      token={session.token}
      username={session.username}
      offline={session.offline}
      onLoggedOut={() => setSession(null)}
    />
  );
}

type InnerProps = {
  token: string;
  username: string;
  offline: boolean;
  onLoggedOut: () => void;
};

function MyWalletsInner({ token, username, offline, onLoggedOut }: InnerProps) {
  const [wallets, setWallets] = useState<Wallet[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Wallet | null>(null); // wallet awaiting delete confirm
  const [notice, setNotice] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  // import form
  const [watchOnly, setWatchOnly] = useState(false);
  const [network, setNetwork] = useState('evm');
  const [name, setName] = useState('');
  const [privKey, setPrivKey] = useState('');
  const [address, setAddress] = useState('');
  const [ackImport, setAckImport] = useState(false);
  const [adding, setAdding] = useState(false);

  const forceLogout = useCallback(() => {
    clearSession();
    onLoggedOut();
  }, [onLoggedOut]);

  const refresh = useCallback(() => {
    setLoading(true);
    setError(null);
    if (offline) {
      setWallets(getCachedWallets(username));
      setNotice('Offline — showing your last-known wallets (read-only). Importing and trade changes need the server.');
      setLoading(false);
      return;
    }
    listWallets(token)
      .then((w) => {
        setWallets(w);
        cacheWallets(username, w);
        setNotice(null);
      })
      .catch((e: unknown) => {
        const msg = e instanceof Error ? e.message : String(e);
        if (e instanceof ApiError ? e.status === 401 : msg.includes('401')) {
          forceLogout();
          return;
        }
        const cached = getCachedWallets(username);
        if (cached.length) {
          setWallets(cached);
          setNotice('Server unreachable — showing your last-known wallets (offline).');
        } else {
          setError(msg);
        }
      })
      .finally(() => setLoading(false));
  }, [token, username, offline, forceLogout]);

  useEffect(() => refresh(), [refresh]);

  const selected = wallets.find((w) => w.id === selectedId) ?? null;
  const ownerCtl = useOwnerKey(selected?.address ?? '');

  const keyValid = KEY_RE.test(privKey.trim());
  const addrValid = ADDRESS_RE.test(address.trim());
  // A raw imported key isn't derived from (or recoverable by) the account's secret phrase, so require an
  // explicit acknowledgment before importing one. Watch-only needs no ack (there's no key to lose).
  const canImport = watchOnly ? addrValid : keyValid && ackImport;

  function resetForm() {
    setName('');
    setPrivKey('');
    setAddress('');
    setAckImport(false);
    setWatchOnly(false);
  }

  function closeImport() {
    setImportOpen(false);
    resetForm();
  }

  async function copyAddr(a: string) {
    try {
      await navigator.clipboard.writeText(a);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked — the address is selectable either way */
    }
  }

  async function handleImport(e: React.FormEvent) {
    e.preventDefault();
    if (!canImport) return;
    setAdding(true);
    setError(null);
    try {
      if (watchOnly) {
        await addWallet(token, {
          venue: 'hyperliquid',
          chain: 'arbitrum',
          address: address.trim(),
          label: name.trim() || undefined,
        });
      } else {
        const key = privKey.trim();
        const addr = addressForKey(key);
        await registerAndVaultKey(token, addr, key, name.trim() || undefined);
      }
      closeImport();
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAdding(false);
    }
  }

  async function handleDeleteWallet(w: Wallet) {
    setError(null);
    try {
      await deleteWallet(token, w.id);
      forgetOwnerKey(w.address);
      if (selectedId === w.id) setSelectedId(null);
      setPendingDelete(null);
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  // ---- detail view (a wallet is selected): identity + trade management, no balances/money actions ----
  if (selected) {
    return (
      <div className="mywallets">
        {error && <div className="mywallets__error">{error}</div>}
        {notice && <div className="mywallets__notice">{notice}</div>}
        <div className="mywallets__detail">
          <div className="mywallets__detail-head">
            <button className="mywallets__back" onClick={() => setSelectedId(null)}>
              ← Wallets
            </button>
            <span className="mywallets__detail-name">{selected.label || 'Unnamed wallet'}</span>
            {selected.sub_account && <span className="mywallets__detail-book">{selected.sub_account}</span>}
          </div>

          <div className="mywallet-addr">
            <code className="mywallet-addr__val">{selected.address}</code>
            <button className={`mywallet-addr__copy${copied ? ' is-copied' : ''}`} onClick={() => copyAddr(selected.address)}>
              {copied ? 'Copied ✓' : 'Copy'}
            </button>
          </div>

          <TradeToggle
            token={token}
            wallet={selected}
            ownerCtl={ownerCtl}
            onChanged={(w) => setWallets((ws) => ws.map((x) => (x.id === w.id ? w : x)))}
          />

          <button className="mywallets__remove-link" onClick={() => setPendingDelete(selected)}>
            Remove this wallet
          </button>
        </div>

        <DeleteConfirm pending={pendingDelete} onCancel={() => setPendingDelete(null)} onConfirm={handleDeleteWallet} />
      </div>
    );
  }

  // ---- list view ----
  return (
    <div className="mywallets">
      {error && <div className="mywallets__error">{error}</div>}

      {!offline && (
        <div className="mywallets__toolbar">
          <button className="mywallets__addbtn" onClick={() => setImportOpen(true)}>
            ＋ Import wallet
          </button>
        </div>
      )}

      {loading ? (
        <div className="mywallets__status">Loading…</div>
      ) : wallets.length === 0 ? (
        <div className="mywallets__status">No wallets yet — import one to get started.</div>
      ) : (
        <div className="mywallets__list">
          {wallets.map((w) => {
            const canSign = hasOwnerKey(w.address);
            return (
              <div key={w.id} className="mywallet-row">
                <button className="mywallet-row__open" onClick={() => setSelectedId(w.id)} title="Manage this wallet">
                  <span className="mywallet-row__name">
                    {w.label || 'Unnamed wallet'}
                    {w.trade_enabled ? (
                      <span className="mywallet-row__trade">● trading</span>
                    ) : (
                      !canSign && <span className="mywallet-row__watch">watch-only</span>
                    )}
                  </span>
                  <span className="mywallet-row__addr">{shortAddr(w.address)}</span>
                </button>
                <div className="mywallet-row__actions">
                  <button className="mywallet-row__delete" onClick={() => setPendingDelete(w)}>
                    Remove
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <DeleteConfirm pending={pendingDelete} onCancel={() => setPendingDelete(null)} onConfirm={handleDeleteWallet} />

      <Sheet open={importOpen} onClose={closeImport} title="Import wallet">
        <form className="mywallets__addform" onSubmit={handleImport}>
          <div className="mywallets__modes" role="tablist">
            <button
              type="button"
              className={`mywallets__mode${!watchOnly ? ' mywallets__mode--active' : ''}`}
              onClick={() => setWatchOnly(false)}
            >
              Import key
            </button>
            <button
              type="button"
              className={`mywallets__mode${watchOnly ? ' mywallets__mode--active' : ''}`}
              onClick={() => setWatchOnly(true)}
            >
              Watch only
            </button>
          </div>

          <label className="mywallets__field">
            <span>Name (optional)</span>
            <input
              type="text"
              placeholder="e.g. treasury, long_dip bot"
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoFocus
            />
          </label>

          <label className="mywallets__field">
            <span>Network</span>
            <select className="mywallets__select" value={network} onChange={(e) => setNetwork(e.target.value)}>
              <option value="evm">EVM</option>
              <option value="solana" disabled>Solana (soon)</option>
            </select>
            <span className="mywallets__hint">One EVM key works on every EVM chain + Hyperliquid.</span>
          </label>

          {watchOnly ? (
            <>
              <label className="mywallets__field">
                <span>Wallet address — view-only, no signing</span>
                <input
                  className="mywallets__address-input"
                  type="text"
                  placeholder="0x… (40 hex)"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  spellCheck={false}
                  autoComplete="off"
                />
              </label>
              {address.trim() && !addrValid && (
                <div className="mywallets__hint">Enter a valid 0x… address (40 hex characters).</div>
              )}
            </>
          ) : (
            <>
              <label className="mywallets__field">
                <span>Private key — the address is derived from it; encrypted in this browser, never sent</span>
                <input
                  className="mywallets__address-input"
                  type="password"
                  placeholder="0x… (64 hex)"
                  value={privKey}
                  onChange={(e) => setPrivKey(e.target.value)}
                  spellCheck={false}
                  autoComplete="off"
                />
              </label>
              {privKey.trim() && !keyValid && (
                <div className="mywallets__hint">Enter a 0x… private key (64 hex characters).</div>
              )}
              <label className="mywallets__ack">
                <input type="checkbox" checked={ackImport} onChange={(e) => setAckImport(e.target.checked)} />
                <span>
                  I understand this private key is <strong>not</strong> backed up by my secret phrase — I’ll
                  keep my own copy of it.
                </span>
              </label>
            </>
          )}

          <button type="submit" className="mywallets__save" disabled={adding || !canImport}>
            {adding ? 'Importing…' : watchOnly ? 'Add watch-only wallet' : 'Import wallet'}
          </button>
        </form>
      </Sheet>
    </div>
  );
}

function DeleteConfirm({
  pending,
  onCancel,
  onConfirm,
}: {
  pending: Wallet | null;
  onCancel: () => void;
  onConfirm: (w: Wallet) => void;
}) {
  return (
    <Sheet open={!!pending} onClose={onCancel} title="Remove wallet">
      {pending && (
        <div className="mywallets__confirm">
          <p className="mywallets__confirm-body">
            {pending.trade_enabled ? (
              <>
                Removing <strong>{pending.label || 'this wallet'}</strong> will{' '}
                <strong>revoke its trading privileges for perpetuals</strong>. Its trading agent key is deleted
                and can’t be recovered — you’d have to re-enable trading (approve a new agent) to trade with it
                again.
              </>
            ) : (
              <>
                Remove <strong>{pending.label || 'this wallet'}</strong> from this account? Its locally-stored
                key (if any) is forgotten on this device — make sure you have your secret phrase or a copy of
                the private key before removing it.
              </>
            )}
          </p>
          <button className="mywallets__confirm-danger" onClick={() => onConfirm(pending)}>
            Remove wallet
          </button>
          <button className="mywallets__confirm-cancel" onClick={onCancel}>
            Cancel
          </button>
        </div>
      )}
    </Sheet>
  );
}
