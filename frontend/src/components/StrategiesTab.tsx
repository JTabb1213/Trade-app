import { useEffect, useState } from 'react';
import { listStrategies, type StrategyMetrics } from '../api/strategies';
import { StrategyCard } from './StrategyCard';
import './StrategiesTab.css';

type StrategiesTabProps = {
  refreshKey: number;
};

// default the "since" cutoff to the 2026-07-21 config change (up-gap off + systemd cutover), so the
// cards read as the CURRENT rule by default rather than blended dead-config history. Clear it (empty)
// to see all-time.
const CONFIG_CHANGE_DATE = '2026-07-21';

export function StrategiesTab({ refreshKey }: StrategiesTabProps) {
  const [strategies, setStrategies] = useState<StrategyMetrics[]>([]);
  const [error, setError] = useState<string | null>(null);
  // the "assumed fees/slippage" knob -- round-trip %, applied uniformly across all strategies
  const [costPct, setCostPct] = useState(0.1);
  // only count trades on/after this date; '' = all-time (since inception)
  const [since, setSince] = useState(CONFIG_CHANGE_DATE);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    listStrategies(costPct, since)
      .then((rows) => {
        if (!cancelled) setStrategies(rows);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [costPct, since, refreshKey]);

  return (
    <div className="strategies-tab">
      <div className="strategies-tab__controls">
        <label className="strategies-tab__cost">
          Assumed cost / round trip
          <input
            type="number"
            min={0}
            max={5}
            step={0.01}
            value={costPct}
            onChange={(e) => setCostPct(Math.max(0, Math.min(5, Number(e.target.value) || 0)))}
          />
          %
        </label>
        <label className="strategies-tab__cost">
          Trades since
          <input type="date" value={since} onChange={(e) => setSince(e.target.value)} />
        </label>
        {since && (
          <button className="strategies-tab__clear" onClick={() => setSince('')}>
            all-time
          </button>
        )}
        <span className="strategies-tab__note">
          modelled performance on live signals, net of this assumed fee + slippage — not a wallet's
          real fills{since ? ` · since ${since}` : ' · all-time'}
        </span>
      </div>
      {error && <div className="strategies-tab__error">{error}</div>}
      <div className="strategies-tab__list">
        {strategies.map((s) => (
          <StrategyCard key={s.strategy} summary={s} costPct={costPct} since={since} refreshKey={refreshKey} />
        ))}
      </div>
    </div>
  );
}
