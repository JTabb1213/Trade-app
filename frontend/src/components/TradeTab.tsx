import { useCallback, useEffect, useState } from 'react';
import { clearSession, loadSession, logout as apiLogout } from '../api/auth';
import { listWallets, type Wallet } from '../api/wallets';
import { AuthGate } from './AuthGate';
import { TradeToggle } from './TradeToggle';
import { TradePanel } from './TradePanel';
import { useOwnerKey } from './useOwnerKey';
import './TradeTab.css';

// TradeTab — a dedicated top-level tab for placing/closing real orders (as opposed to My Wallets,
// which is view-only + wallet management). Shares the same login session as My Wallets (same
// localStorage-backed token, see api/auth.ts) so signing in once covers both tabs.

// Auto-selects this wallet by address if it's among the signed-in account's saved wallets — a
// convenience default for the current build/test phase (acct #4 / long_dip, $ balance, easy to
// verify against). Any other saved wallet remains fully selectable; this only affects which one
// is picked FIRST when the tab opens.
const DEFAULT_TEST_ADDRESS = '0x5ee090cD04C849342eAaA3DD0723fFE4FF6a1305';

function shortAddr(a: string): string {
  return a.length > 12 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a;
}

export function TradeTab() {
  const [session, setSession] = useState(() => loadSession());
  if (!session) {
    return (
      <div className="tradetab">
        <AuthGate onAuthenticated={setSession} />
      </div>
    );
  }
  return (
    <TradeTabInner
      token={session.token}
      username={session.username}
      offline={session.offline}
      onLoggedOut={() => setSession(null)}
    />
  );
}

function TradeTabInner({
  token,
  username,
  offline,
  onLoggedOut,
}: {
  token: string;
  username: string;
  offline: boolean;
  onLoggedOut: () => void;
}) {
  const [wallets, setWallets] = useState<Wallet[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const forceLogout = useCallback(() => {
    clearSession();
    onLoggedOut();
  }, [onLoggedOut]);

  const refresh = useCallback(() => {
    if (offline) {
      setLoading(false);
      return; // trading needs the server; nothing to load offline
    }
    setLoading(true);
    setError(null);
    listWallets(token)
      .then((ws) => {
        setWallets(ws);
        setSelectedId((prev) => {
          if (prev && ws.some((w) => w.id === prev)) return prev; // keep the current selection if valid
          const defaultMatch = ws.find((w) => w.address.toLowerCase() === DEFAULT_TEST_ADDRESS.toLowerCase());
          return (defaultMatch ?? ws[0])?.id ?? null;
        });
      })
      .catch((e: unknown) => {
        const msg = e instanceof Error ? e.message : String(e);
        if (msg.includes('401')) forceLogout();
        else setError(msg);
      })
      .finally(() => setLoading(false));
  }, [token, offline, forceLogout]);

  useEffect(() => refresh(), [refresh]);

  async function handleLogout() {
    try {
      await apiLogout(token);
    } finally {
      forceLogout();
    }
  }

  const selected = wallets.find((w) => w.id === selectedId) ?? null;
  const ownerCtl = useOwnerKey(selected?.address ?? '');

  return (
    <div className="tradetab">
      <div className="tradetab__header">
        <div className="tradetab__user">
          Signed in as <strong>{username}</strong>
        </div>
        <button className="tradetab__logout" onClick={handleLogout}>
          Log out
        </button>
      </div>

      {error && <div className="tradetab__error">{error}</div>}

      {offline ? (
        <div className="tradetab__status">
          You’re offline — trading and money movement both need a live server connection. Your wallets are
          still viewable on the <strong>My Wallets</strong> tab.
        </div>
      ) : loading ? (
        <div className="tradetab__status">Loading…</div>
      ) : wallets.length === 0 ? (
        <div className="tradetab__status">
          No wallets yet — add one in the <strong>My Wallets</strong> tab first.
        </div>
      ) : (
        <>
          <label className="tradetab__selector">
            <span>Wallet</span>
            <select
              value={selectedId ?? ''}
              onChange={(e) => setSelectedId(Number(e.target.value))}
            >
              {wallets.map((w) => (
                <option key={w.id} value={w.id}>
                  {(w.label || 'Unnamed wallet') + ' — ' + shortAddr(w.address)}
                  {w.trade_enabled ? ' (trading enabled)' : ''}
                </option>
              ))}
            </select>
          </label>

          {selected && (
            <div className="tradetab__body">
              <TradeToggle
                token={token}
                wallet={selected}
                ownerCtl={ownerCtl}
                onChanged={(w) => setWallets((ws) => ws.map((x) => (x.id === w.id ? w : x)))}
              />
              <TradePanel token={token} wallet={selected} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
