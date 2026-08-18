import { useEffect, useState } from 'react';
import './WalletLookup.css';
import {
  getWalletHistory,
  lookupWallet,
  type WalletHistory,
  type WalletOverview,
  type WalletSubscription,
} from '../api/lookup';
import { getWalletActivity, type WalletActivity } from '../api/activity';
import { getWalletActivityLocal } from '../api/meActivity';
import { getPortfolioHoldings, type Holding, type WalletHoldings } from '../api/mePortfolio';
import { ActivitySummary, RoundTripsTable, TransfersTable } from './ActivityTables';
import { StatTile } from './StatTile';
import { WalletPerformanceChart } from './WalletPerformanceChart';
import { formatUSD } from '../format';

// WalletDetail — the full read-only picture of ONE wallet address: which strategy it's subscribed to
// (if any), performance history, balances (on-chain USDC / HL spot / HL perp), open positions, and
// real trade/transfer activity. Extracted from WalletLookup so it can be reused: WalletLookup drives
// it from a typed-in address, and the My Wallets tab drives it from a saved, labeled wallet.
//
// Two data paths: the default reads LIVE from Hyperliquid (/lookup + /lookup/activity) — used by the
// login-less Wallet Lookup tab for any address. `local` reads the account's LOCAL mirror instead
// (/me/portfolio/holdings + /me/activity) — used by the signed-in Wallets tab so it loads fast (no live
// HL round-trip on every open), at the cost of the strategy-subscription card (that's a Lookup concern).

// showChart=false drops the Performance section (and its HL portfolio call) — used by the Wallets tab, where
// the per-wallet chart isn't wanted; Wallet Lookup keeps it (default true). local=true switches the whole
// view to the fast local mirror.
export function WalletDetail({
  address,
  showChart = true,
  local = false,
  token,
  onOpenAsset,
}: {
  address: string;
  showChart?: boolean;
  local?: boolean;
  token?: string;
  onOpenAsset?: (canonical: string) => void;
}) {
  if (local && token) {
    return <LocalWalletDetail address={address} token={token} onOpenAsset={onOpenAsset} />;
  }
  return <LiveWalletDetail address={address} showChart={showChart} />;
}

// ---- the fast LOCAL-mirror view (Wallets tab): balances + positions + activity from /me, no live HL ----
function LocalWalletDetail({
  address,
  token,
  onOpenAsset,
}: {
  address: string;
  token: string;
  onOpenAsset?: (canonical: string) => void;
}) {
  const [wallet, setWallet] = useState<WalletHoldings | null>(null);
  const [activity, setActivity] = useState<WalletActivity | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activityError, setActivityError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setWallet(null);
    setActivity(null);
    setActivityError(null);
    getPortfolioHoldings(token)
      .then((r) => {
        if (cancelled) return;
        setWallet(r.wallets.find((w) => (w.address ?? '').toLowerCase() === address.toLowerCase()) ?? null);
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !cancelled && setLoading(false));
    getWalletActivityLocal(token, address).then(
      (a) => !cancelled && setActivity(a),
      (e) => !cancelled && setActivityError(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      cancelled = true;
    };
  }, [address, token]);

  if (error) return <div className="wallet-lookup__error">{error}</div>;

  // clickable per-asset rows (coins + perp positions), biggest first
  const chartable = (wallet?.holdings ?? [])
    .filter((h) => h.domain !== 'cash' && h.value !== null)
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

  return (
    <div className="wallet-lookup__result">
      <div className="wallet-lookup__address">{address}</div>

      <section className="wallet-lookup__section">
        <h3 className="wallet-lookup__heading">Balances</h3>
        {wallet ? (
          <div className="wallet-lookup__tiles">
            <StatTile label="Cash" value={formatUSD(wallet.cash)} />
            <StatTile label="Coins" value={formatUSD(wallet.coins)} />
            <StatTile label="Perps" value={formatUSD(wallet.perps)} />
            <StatTile label="Total" value={formatUSD(wallet.total)} />
          </div>
        ) : (
          <p className="wallet-lookup__empty">{loading ? 'Loading…' : 'No holdings synced yet.'}</p>
        )}
      </section>

      {chartable.length > 0 && (
        <section className="wallet-lookup__section">
          <h3 className="wallet-lookup__heading">Holdings</h3>
          <div className="wallet-lookup__holdings">
            {chartable.map((h) => (
              <HoldingRow key={`${h.domain}-${h.asset}-${h.network}`} h={h} onOpenAsset={onOpenAsset} />
            ))}
          </div>
        </section>
      )}

      <section className="wallet-lookup__section">
        <h3 className="wallet-lookup__heading">Open positions</h3>
        {activity ? (
          <RoundTripsTable trips={activity.open_positions} emptyText="No open positions right now." position />
        ) : activityError ? (
          <p className="wallet-lookup__empty">Couldn’t load: {activityError}</p>
        ) : (
          <p className="wallet-lookup__empty">Loading…</p>
        )}
      </section>

      <section className="wallet-lookup__section">
        <h3 className="wallet-lookup__heading">Activity</h3>
        {activity ? (
          <>
            <ActivitySummary totals={activity.totals} />
            <h4 className="wallet-lookup__subheading">Trades</h4>
            <RoundTripsTable trips={activity.round_trips} />
            <h4 className="wallet-lookup__subheading">Transfers &amp; funding movements</h4>
            <TransfersTable transfers={activity.transfers} />
          </>
        ) : activityError ? (
          <p className="wallet-lookup__empty">Couldn’t load activity: {activityError}</p>
        ) : (
          <p className="wallet-lookup__empty">Loading activity…</p>
        )}
      </section>
    </div>
  );
}

function HoldingRow({ h, onOpenAsset }: { h: Holding; onOpenAsset?: (canonical: string) => void }) {
  const sub =
    h.kind === 'perp'
      ? `${h.direction ?? ''} · ${Math.abs(h.quantity)}`
      : `${h.quantity} ${h.asset}`;
  const inner = (
    <>
      <span className="wallet-lookup__hrow-lead">
        <span className="wallet-lookup__hrow-asset">{h.asset}</span>
        <span className="wallet-lookup__hrow-sub">{sub}</span>
      </span>
      <span className="wallet-lookup__hrow-right">
        <span className="wallet-lookup__hrow-val">{formatUSD(h.value)}</span>
        {onOpenAsset && <span className="wallet-lookup__hrow-caret">›</span>}
      </span>
    </>
  );
  return onOpenAsset ? (
    <button className="wallet-lookup__hrow wallet-lookup__hrow--btn" onClick={() => onOpenAsset(h.asset)}>
      {inner}
    </button>
  ) : (
    <div className="wallet-lookup__hrow">{inner}</div>
  );
}

function SubscriptionRow({ sub }: { sub: WalletSubscription }) {
  // A known account with no subscription row yet (strategy === null) vs. an actual subscription.
  if (!sub.strategy) {
    return (
      <div className="wallet-lookup__sub">
        <span className="wallet-lookup__sub-name">{sub.account_name}</span>
        <span className="wallet-lookup__sub-none">registered account · no strategy subscribed</span>
      </div>
    );
  }
  const paused = sub.subscription_active === 0 || sub.account_active === 0;
  return (
    <div className="wallet-lookup__sub">
      <span className="wallet-lookup__sub-strategy">{sub.strategy}</span>
      <span className="wallet-lookup__sub-meta">
        {formatUSD(sub.trade_usd)}/trade · {sub.leverage}x · {sub.isolated ? 'isolated' : 'cross'}
      </span>
      <span className={`wallet-lookup__badge ${paused ? 'is-paused' : 'is-active'}`}>
        {paused ? 'paused' : 'active'}
      </span>
    </div>
  );
}

// "on xyz dex", "on main dex", or "main + xyz" — where the perp collateral actually sits.
function perpDexNote(byDex: Record<string, number> | null): string | null {
  if (!byDex) return null;
  const live = Object.entries(byDex).filter(([, v]) => v > 0).map(([k]) => k);
  if (live.length === 0) return null;
  if (live.length === 1) return `on ${live[0]} dex`;
  return live.join(' + ');
}

// ---- the LIVE Hyperliquid view (Wallet Lookup, any address): subscriptions + balances + activity ----
function LiveWalletDetail({ address, showChart = true }: { address: string; showChart?: boolean }) {
  const [result, setResult] = useState<WalletOverview | null>(null);
  const [history, setHistory] = useState<WalletHistory | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [activity, setActivity] = useState<WalletActivity | null>(null);
  const [activityError, setActivityError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // A `cancelled` guard so a fast address switch (clicking between saved wallets) can't let a
    // slow in-flight response overwrite the newer one.
    let cancelled = false;
    setLoading(true);
    setError(null);
    setResult(null);
    setHistory(null);
    setHistoryError(null);
    setActivity(null);
    setActivityError(null);
    // Three independent requests: the balances/subscription card (fast, local DB + a few reads), the
    // performance history (HL portfolio), and the trade/transfer activity (HL fills). Fire in
    // parallel; each failure is caught on its own so one dead upstream can't blank the others.
    const historyPromise = showChart
      ? getWalletHistory(address).then(
          (h) => !cancelled && setHistory(h),
          (e) => !cancelled && setHistoryError(e instanceof Error ? e.message : String(e)),
        )
      : Promise.resolve();
    const activityPromise = getWalletActivity(address).then(
      (a) => !cancelled && setActivity(a),
      (e) => !cancelled && setActivityError(e instanceof Error ? e.message : String(e)),
    );
    lookupWallet(address)
      .then((r) => !cancelled && setResult(r))
      .catch((e) => {
        if (!cancelled) {
          setResult(null);
          setError(e instanceof Error ? e.message : String(e));
        }
      })
      .finally(() => !cancelled && setLoading(false));
    void Promise.all([historyPromise, activityPromise]);
    return () => {
      cancelled = true;
    };
  }, [address, showChart]);

  const b = result?.balances;
  const dexNote = b ? perpDexNote(b.hl_perp_by_dex) : null;
  // One strategy per wallet (schema-enforced), so a single name is enough to tag any open position.
  const stratName = result?.subscriptions.find((s) => s.strategy)?.strategy ?? null;

  if (error) return <div className="wallet-lookup__error">{error}</div>;
  if (!result || !b) return <p className="wallet-lookup__empty">{loading ? 'Loading…' : null}</p>;

  return (
    <div className="wallet-lookup__result">
      <div className="wallet-lookup__address">{result.address}</div>

      {showChart && (
        <section className="wallet-lookup__section">
          <h3 className="wallet-lookup__heading">Performance</h3>
          {history ? (
            <WalletPerformanceChart history={history} />
          ) : historyError ? (
            <p className="wallet-lookup__empty">Couldn’t load performance history: {historyError}</p>
          ) : (
            <p className="wallet-lookup__empty">Loading history…</p>
          )}
        </section>
      )}

      <section className="wallet-lookup__section">
        <h3 className="wallet-lookup__heading">Subscriptions</h3>
        {result.subscriptions.length === 0 ? (
          <p className="wallet-lookup__empty">
            Not a registered account — not subscribed to any strategy.
          </p>
        ) : (
          result.subscriptions.map((s) => <SubscriptionRow key={s.account_name} sub={s} />)
        )}
      </section>

      <section className="wallet-lookup__section">
        <h3 className="wallet-lookup__heading">Balances</h3>
        <div className="wallet-lookup__tiles">
          <StatTile label="On-chain USDC (Arbitrum)" value={formatUSD(b.onchain_usdc)} />
          <StatTile label="HL spot" value={formatUSD(b.hl_spot_usdc)} />
          <StatTile label={`HL perp${dexNote ? ` · ${dexNote}` : ''}`} value={formatUSD(b.hl_perp)} />
          <StatTile label="Total" value={formatUSD(b.total)} />
        </div>
      </section>

      {result.errors && (
        <div className="wallet-lookup__warnings">
          {Object.entries(result.errors).map(([source, msg]) => (
            <div key={source} className="wallet-lookup__warning">
              ⚠ couldn’t read {source}: {msg}
            </div>
          ))}
        </div>
      )}

      <section className="wallet-lookup__section">
        <h3 className="wallet-lookup__heading">
          Open positions{stratName ? <span className="wallet-lookup__heading-tag"> · {stratName}</span> : null}
        </h3>
        {activity ? (
          <RoundTripsTable trips={activity.open_positions} emptyText="No open positions right now." />
        ) : activityError ? (
          <p className="wallet-lookup__empty">Couldn’t load: {activityError}</p>
        ) : (
          <p className="wallet-lookup__empty">Loading…</p>
        )}
      </section>

      <section className="wallet-lookup__section">
        <h3 className="wallet-lookup__heading">Activity</h3>
        {activity ? (
          <>
            <ActivitySummary totals={activity.totals} />
            <h4 className="wallet-lookup__subheading">Trades</h4>
            <RoundTripsTable trips={activity.round_trips} />
            <h4 className="wallet-lookup__subheading">Transfers &amp; funding movements</h4>
            <TransfersTable transfers={activity.transfers} />
            {activity.errors && (
              <div className="activity__warnings">
                {Object.entries(activity.errors).map(([src, msg]) => (
                  <div key={src}>⚠ couldn’t read {src}: {msg}</div>
                ))}
              </div>
            )}
          </>
        ) : activityError ? (
          <p className="wallet-lookup__empty">Couldn’t load activity: {activityError}</p>
        ) : (
          <p className="wallet-lookup__empty">Loading activity…</p>
        )}
      </section>
    </div>
  );
}
