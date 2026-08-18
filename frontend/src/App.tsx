import { useEffect, useRef, useState, type ReactNode } from 'react';
import './App.css';
import { refreshStrategies } from './api/strategies';
import { AccountMenu } from './components/AccountMenu';
import { StrategiesTab } from './components/StrategiesTab';
import { WalletLookup } from './components/WalletLookup';
import { MarketChart } from './components/MarketChart';
import { PortfolioTab } from './components/PortfolioTab';

// SCOPE: five views -- Portfolio (your total account value, the home), Strategies (live per-strategy
// performance), Markets (charts + trade, via the chart page's Trade sheet), and Wallet Lookup (any
// address, login-less). Trading (place/close orders) lives on Markets; enabling trading lives on the
// Home Perps tile and the profile Wallets manager -- no separate Trade tab.
type Tab = 'portfolio' | 'strategies' | 'markets' | 'lookup';

type NavItem = { tab: Tab; label: string; icon: ReactNode; primary?: boolean };

// Bottom-bar (mobile) shows the `primary` items; the desktop top nav shows all. Wallet management moved
// off the nav into the profile menu (AccountMenu → Wallets); money actions live on the Home domain tiles.
const NAV: NavItem[] = [
  { tab: 'portfolio', label: 'Home', primary: true, icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 11l9-7 9 7M5 10v10h14V10" /></svg>
  ) },
  { tab: 'markets', label: 'Markets', primary: true, icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M4 18l5-6 4 3 6-8" /></svg>
  ) },
  { tab: 'strategies', label: 'Strategies', primary: true, icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M4 7h16M4 12h16M4 17h10" /></svg>
  ) },
  { tab: 'lookup', label: 'Lookup', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="11" cy="11" r="7" /><path d="M21 21l-4-4" /></svg>
  ) },
];

function App() {
  // Home is the Portfolio tab. A shared /?address=0x… link still lands directly on Wallet Lookup.
  const [tab, setTab] = useState<Tab>(() =>
    new URLSearchParams(window.location.search).has('address') ? 'lookup' : 'portfolio',
  );
  const [refreshKey, setRefreshKey] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [canBack, setCanBack] = useState(false);
  const depthRef = useRef(0); // how many in-app navigations deep we are (for the Back button's visibility)

  // Navigate between tabs THROUGH the browser history: each move pushes an entry, so the browser Back button
  // (and our own) steps back within the app instead of leaving to the page you came from. popstate applies
  // the previous tab.
  const navigate = (t: Tab) => {
    if (t === tab) return;
    window.history.pushState({ tab: t }, '');
    depthRef.current += 1;
    setCanBack(true);
    setTab(t);
  };

  useEffect(() => {
    window.history.replaceState({ tab }, ''); // seed the current entry so the first popstate has a tab
    const onPop = (e: PopStateEvent) => {
      const t = (e.state?.tab as Tab | undefined) ?? 'portfolio';
      setTab(t);
      depthRef.current = Math.max(0, depthRef.current - 1);
      setCanBack(depthRef.current > 0);
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Markets' selected asset is lifted here so a holding anywhere (Portfolio drill-down, a wallet's balances)
  // can deep-link into the chart: setMarketSymbol + switch to Markets.
  const [marketSymbol, setMarketSymbol] = useState('BTC');
  const openAsset = (canonical: string) => {
    setMarketSymbol(canonical);
    navigate('markets');
  };

  async function handleRefresh() {
    setRefreshing(true);
    setError(null);
    try {
      await refreshStrategies();
      setRefreshKey((k) => k + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        {canBack && (
          <button className="topbar__back" onClick={() => window.history.back()} aria-label="Go back">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M15 18l-6-6 6-6" /></svg>
          </button>
        )}
        <div className="topbar__brand">
          <span className="topbar__mark">a</span>
          <span className="topbar__name">aa</span>
        </div>
        <nav className="topbar__nav">
          {NAV.map((n) => (
            <button
              key={n.tab}
              className={tab === n.tab ? 'is-active' : ''}
              onClick={() => navigate(n.tab)}
            >
              {n.label}
            </button>
          ))}
        </nav>
        <div className="topbar__actions">
          {tab === 'strategies' && (
            <button className="topbar__refresh" onClick={handleRefresh} disabled={refreshing}>
              {refreshing ? 'Refreshing…' : 'Refresh'}
            </button>
          )}
          <AccountMenu />
        </div>
      </header>

      <main className="app__main">
        {error && <div className="app__error">{error}</div>}
        {tab === 'portfolio' && <PortfolioTab onOpenAsset={openAsset} />}
        {tab === 'strategies' && <StrategiesTab refreshKey={refreshKey} />}
        {tab === 'markets' && <MarketChart symbol={marketSymbol} onSymbolChange={setMarketSymbol} />}
        {tab === 'lookup' && <WalletLookup />}
      </main>

      <nav className="tabbar" aria-label="Primary">
        {NAV.filter((n) => n.primary).map((n) => (
          <button
            key={n.tab}
            className={tab === n.tab ? 'is-active' : ''}
            onClick={() => navigate(n.tab)}
            aria-current={tab === n.tab ? 'page' : undefined}
          >
            {n.icon}
            <span>{n.label}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}

export default App;
