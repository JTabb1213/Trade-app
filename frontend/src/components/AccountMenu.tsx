import { useEffect, useRef, useState } from 'react';
import {
  beginAddAccount,
  clearSession,
  forceLoginNext,
  knownAccounts,
  lastUsername,
  loadSession,
  logout as apiLogout,
  switchToAccount,
} from '../api/auth';
import { getThemePref, setThemePref, type ThemePref } from '../ui/theme';
import { SecuritySheet } from './SecuritySheet';
import { AllAccountsSummary } from './AllAccountsSummary';
import { Sheet } from './Sheet';
import { MyWallets } from './MyWallets';
import { TradingLimits } from './TradingLimits';
import './AccountMenu.css';

// AccountMenu — the portfolio avatar (top-right) and its dropdown. Switches between the MAIN accounts known on
// this device (Phase C), toggles appearance, opens the Security tab (keys / phrase / sync), and logs out.
// Account switching is reload-based: pick an account → it's greeted on reload and re-authenticated via the
// unlock/login screen (session + vault key are memory-only, so a clean reload is the safe way to swap them).

function initials(name: string): string {
  const s = name.trim();
  if (!s) return '·';
  const parts = s.split(/[\s_-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return s.slice(0, 2).toUpperCase();
}

const THEMES: { key: ThemePref; label: string }[] = [
  { key: 'system', label: 'Auto' },
  { key: 'light', label: 'Light' },
  { key: 'dark', label: 'Dark' },
];

export function AccountMenu() {
  const [open, setOpen] = useState(false);
  const [secOpen, setSecOpen] = useState(false);
  const [walletsOpen, setWalletsOpen] = useState(false);
  const [limitsOpen, setLimitsOpen] = useState(false);
  const [allOpen, setAllOpen] = useState(false);
  const [pref, setPref] = useState<ThemePref>(() => getThemePref());
  const ref = useRef<HTMLDivElement>(null);

  const session = loadSession();
  const token = session && !session.offline ? session.token : null;
  const active = session?.username ?? lastUsername();
  const known = knownAccounts();
  const accounts =
    active && !known.some((a) => a.toLowerCase() === active.toLowerCase()) ? [active, ...known] : known;

  useEffect(() => {
    if (!open) return;
    function onDown(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false);
    }
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  function chooseTheme(t: ThemePref) {
    setThemePref(t);
    setPref(t);
  }

  function switchAcct(u: string) {
    if (active && u.toLowerCase() === active.toLowerCase()) {
      setOpen(false);
      return;
    }
    switchToAccount(u);
    window.location.reload();
  }

  function addAcct() {
    beginAddAccount();
    window.location.reload();
  }

  async function handleLogout() {
    const s = loadSession();
    try {
      if (s?.token) await apiLogout(s.token);
    } finally {
      clearSession();
      forceLoginNext(); // land on the sign-in screen, not the one-tap unlock
      window.location.reload();
    }
  }

  return (
    <div className="acctmenu" ref={ref}>
      <button
        className="acctmenu__avatar"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Account menu"
      >
        {initials(active)}
      </button>

      {open && (
        <div className="acctmenu__pop" role="menu">
          {accounts.length > 0 && (
            <>
              <div className="acctmenu__h">Accounts</div>
              {accounts.map((u) => {
                const isActive = active && u.toLowerCase() === active.toLowerCase();
                return (
                  <button
                    key={u}
                    className="acctmenu__acct"
                    onClick={() => switchAcct(u)}
                    role="menuitemradio"
                    aria-checked={!!isActive}
                  >
                    <span className="acctmenu__dot">{initials(u)}</span>
                    <span className="acctmenu__who">
                      <b>{u}</b>
                      {isActive && <span>signed in</span>}
                    </span>
                    {isActive && <span className="acctmenu__chk">✓</span>}
                  </button>
                );
              })}
            </>
          )}
          <button className="acctmenu__soft" onClick={addAcct} role="menuitem">
            ＋ Add account
          </button>

          <div className="acctmenu__div" />

          {token && (
            <button
              className="acctmenu__row"
              onClick={() => {
                setAllOpen(true);
                setOpen(false);
              }}
              role="menuitem"
            >
              <span>All accounts<br /><span className="acctmenu__sub">total value &amp; breakdown</span></span>
              <span className="acctmenu__mut">›</span>
            </button>
          )}

          {token && (
            <button
              className="acctmenu__row"
              onClick={() => {
                setWalletsOpen(true);
                setOpen(false);
              }}
              role="menuitem"
            >
              <span>Wallets<br /><span className="acctmenu__sub">addresses, trading &amp; import</span></span>
              <span className="acctmenu__mut">›</span>
            </button>
          )}

          {token && (
            <button
              className="acctmenu__row"
              onClick={() => {
                setLimitsOpen(true);
                setOpen(false);
              }}
              role="menuitem"
            >
              <span>Trading limits<br /><span className="acctmenu__sub">max order size for perps</span></span>
              <span className="acctmenu__mut">›</span>
            </button>
          )}

          <div className="acctmenu__row acctmenu__row--static">
            <span>Appearance</span>
            <span className="acctmenu__seg">
              {THEMES.map((t) => (
                <button key={t.key} className={pref === t.key ? 'is-on' : ''} onClick={() => chooseTheme(t.key)}>
                  {t.label}
                </button>
              ))}
            </span>
          </div>

          <button
            className="acctmenu__row"
            onClick={() => {
              setSecOpen(true);
              setOpen(false);
            }}
            role="menuitem"
          >
            <span>Security<br /><span className="acctmenu__sub">keys, phrase &amp; cloud sync</span></span>
            <span className="acctmenu__mut">›</span>
          </button>

          {active && (
            <>
              <div className="acctmenu__div" />
              <button className="acctmenu__row acctmenu__logout" onClick={handleLogout} role="menuitem">
                Log out
              </button>
            </>
          )}
        </div>
      )}

      <SecuritySheet open={secOpen} onClose={() => setSecOpen(false)} />
      <Sheet open={walletsOpen} onClose={() => setWalletsOpen(false)} title="Wallets">
        <MyWallets />
      </Sheet>
      <Sheet open={limitsOpen} onClose={() => setLimitsOpen(false)} title="Trading limits">
        <TradingLimits />
      </Sheet>
      {token && (
        <AllAccountsSummary open={allOpen} onClose={() => setAllOpen(false)} token={token} />
      )}
    </div>
  );
}
