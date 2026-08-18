import { useCallback, useEffect, useState } from 'react';
import { clearSession, logout as apiLogout } from '../api/auth';
import { addWallet, deleteWallet, getBalance, listWallets, type SpotBalance, type Wallet } from '../api/wallets';
import { formatUSD } from '../format';
import './WalletsPanel.css';

type WalletsPanelProps = {
  token: string;
  username: string;
  onLoggedOut: () => void;
};

type BalanceState = SpotBalance | 'loading' | 'error';

// First slice of ACCOUNTS_DESIGN.md's vision: log in, add a wallet by ADDRESS ONLY (no private key
// ever touches this app), see its live HL spot balance. Signing/subscriptions come later.
export function WalletsPanel({ token, username, onLoggedOut }: WalletsPanelProps) {
  const [wallets, setWallets] = useState<Wallet[]>([]);
  const [balances, setBalances] = useState<Record<number, BalanceState>>({});
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [address, setAddress] = useState('');
  const [label, setLabel] = useState('');
  const [adding, setAdding] = useState(false);

  function fetchBalance(walletId: number) {
    setBalances((b) => ({ ...b, [walletId]: 'loading' }));
    getBalance(token, walletId)
      .then((bal) => setBalances((b) => ({ ...b, [walletId]: bal })))
      .catch(() => setBalances((b) => ({ ...b, [walletId]: 'error' })));
  }

  const refresh = useCallback(() => {
    setLoading(true);
    setError(null);
    listWallets(token)
      .then((ws) => {
        setWallets(ws);
        ws.forEach((w) => fetchBalance(w.id));
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  useEffect(() => refresh(), [refresh]);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    setAdding(true);
    setError(null);
    try {
      await addWallet(token, { venue: 'hyperliquid', chain: 'arbitrum', address, label: label || undefined });
      setAddress('');
      setLabel('');
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAdding(false);
    }
  }

  async function handleDelete(walletId: number) {
    setError(null);
    try {
      await deleteWallet(token, walletId);
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleLogout() {
    try {
      await apiLogout(token);
    } finally {
      clearSession();
      onLoggedOut();
    }
  }

  return (
    <div className="wallets-panel">
      <div className="wallets-panel__header">
        <div>
          Signed in as <strong>{username}</strong>
        </div>
        <button onClick={handleLogout}>Log out</button>
      </div>

      {error && <div className="wallets-panel__error">{error}</div>}

      <form className="wallets-panel__add" onSubmit={handleAdd}>
        <input
          placeholder="Hyperliquid address (0x…)"
          value={address}
          onChange={(e) => setAddress(e.target.value)}
          required
        />
        <input placeholder="Label (optional)" value={label} onChange={(e) => setLabel(e.target.value)} />
        <button type="submit" disabled={adding}>
          {adding ? 'Adding…' : 'Add wallet'}
        </button>
      </form>

      {loading && <div className="wallets-panel__status">loading…</div>}

      <div className="wallets-panel__list">
        {wallets.map((w) => {
          const bal = balances[w.id];
          const others = bal && bal !== 'loading' && bal !== 'error'
            ? bal.balances.filter((b) => b.coin !== 'USDC')
            : [];
          return (
            <div className="wallet-row" key={w.id}>
              <div className="wallet-row__main">
                <div className="wallet-row__label">{w.label || w.venue}</div>
                <div className="wallet-row__address">{w.address}</div>
              </div>
              <div className="wallet-row__balance">
                {bal === 'loading' && '…'}
                {bal === 'error' && <span className="wallet-row__balance-error">balance unavailable</span>}
                {bal && bal !== 'loading' && bal !== 'error' && (
                  <>
                    {formatUSD(bal.usdc)} USDC
                    {others.length > 0 && <span className="wallet-row__other"> + {others.length} other</span>}
                  </>
                )}
              </div>
              <button className="wallet-row__delete" onClick={() => handleDelete(w.id)}>
                Remove
              </button>
            </div>
          );
        })}
        {!loading && wallets.length === 0 && (
          <div className="wallets-panel__status">No wallets yet — add one above.</div>
        )}
      </div>
    </div>
  );
}
