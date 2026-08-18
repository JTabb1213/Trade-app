import { useEffect, useState } from 'react';
import { getAccountState } from '../api/hyperliquid';
import { getStats, type AccountStats } from '../api/portfolio';
import { formatPct, formatRatio, formatUSD } from '../format';
import { StatTile } from './StatTile';
import './AccountCard.css';

type AccountCardProps = {
  account: string;
  /** bumping this forces a refetch -- set by the app-level "Refresh" button */
  refreshKey: number;
};

export function AccountCard({ account, refreshKey }: AccountCardProps) {
  const [equity, setEquity] = useState<number | null>(null);
  const [stats, setStats] = useState<AccountStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([getAccountState(account), getStats(account)])
      .then(([state, statsResult]) => {
        if (cancelled) return;
        setEquity(state.total_equity);
        setStats(statsResult);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [account, refreshKey]);

  return (
    <div className="account-card">
      <div className="account-card__header">{account}</div>
      {loading && <div className="account-card__status">loading…</div>}
      {error && <div className="account-card__status account-card__status--error">{error}</div>}
      {!loading && !error && stats && (
        <div className="account-card__tiles">
          <StatTile label="Equity" value={formatUSD(equity)} />
          <StatTile label="Win rate" value={formatPct(stats.win_rate)} />
          <StatTile label="Profit factor" value={formatRatio(stats.profit_factor)} />
          <StatTile
            label="Net PnL"
            value={formatUSD(stats.net_pnl)}
            deltaGood={stats.n_closes > 0 ? stats.net_pnl >= 0 : null}
          />
          <StatTile label="Closed trades" value={String(stats.n_closes)} />
          <StatTile label="Total fees" value={formatUSD(stats.total_fees)} />
        </div>
      )}
      {!loading && !error && stats && stats.n_excluded_outside_universe > 0 && (
        <div className="account-card__note">
          {stats.n_excluded_outside_universe} closed fill{stats.n_excluded_outside_universe === 1 ? '' : 's'} on
          this account excluded from the numbers above (coin isn't in this strategy's own universe —
          a manual trade or leftover test fill)
        </div>
      )}
    </div>
  );
}
