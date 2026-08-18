import { useEffect, useState } from 'react';
import { getStrategy, type EquityPoint, type StrategyMetrics } from '../api/strategies';
import { formatDate, formatPct, formatPctPoints, formatRatio } from '../format';
import { EquityCurve } from './EquityCurve';
import { StatTile } from './StatTile';
import './Activity.css';
import './StrategyCard.css';

type StrategyCardProps = {
  /** summary row from the list endpoint (no equity_curve) -- shown immediately */
  summary: StrategyMetrics;
  costPct: number;
  since: string;
  refreshKey: number;
};

// exit ISO timestamp -> short local date+time, matching ActivityTables' style.
function when(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? '—'
    : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function price(n: number | null): string {
  if (n === null || Number.isNaN(n)) return '—';
  return n.toLocaleString(undefined, { maximumFractionDigits: Math.abs(n) < 10 ? 4 : 2 });
}

// The strategy's own logged trades -- straight from the detector's JSONL (already ingested into
// sqlite for the metrics above), NOT a live Hyperliquid read. gross/net are modelled percentages
// (net = gross - the assumed cost shown in the card header), not real dollar fees -- that real-money
// view lives on the Wallet Lookup tab for the account actually trading this strategy.
function TradesTable({ points }: { points: EquityPoint[] }) {
  if (points.length === 0) return <p className="activity__empty">No completed trades yet.</p>;
  const rows = [...points].reverse(); // most recent first
  return (
    <div className="activity__scroll">
      <table className="activity__table">
        <thead>
          <tr>
            <th>Closed</th>
            <th>Symbol</th>
            <th>Side</th>
            <th className="num">Entry</th>
            <th className="num">Exit</th>
            <th className="num">Gross</th>
            <th className="num">Net</th>
            <th>Reason</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p, i) => (
            <tr key={`${p.symbol}-${p.ts}-${i}`}>
              <td>{when(p.ts)}</td>
              <td className="activity__coin">{p.symbol ?? '—'}</td>
              <td>
                {p.side && <span className={`activity__dir activity__dir--${p.side}`}>{p.side}</span>}
              </td>
              <td className="num">{price(p.entry_price)}</td>
              <td className="num">{price(p.exit_price)}</td>
              <td className={`num ${p.gross_pct > 0 ? 'good' : p.gross_pct < 0 ? 'bad' : ''}`}>
                {formatPctPoints(p.gross_pct, true)}
              </td>
              <td className={`num ${p.net_pct > 0 ? 'good' : p.net_pct < 0 ? 'bad' : ''}`}>
                {formatPctPoints(p.net_pct, true)}
              </td>
              <td className="activity__muted">{p.reason ?? ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function StrategyCard({ summary, costPct, since, refreshKey }: StrategyCardProps) {
  const [detail, setDetail] = useState<StrategyMetrics | null>(null);
  const [showInfo, setShowInfo] = useState(false);
  const [showTrades, setShowTrades] = useState(false);

  // fetch the detail (with equity_curve) for this strategy; summary carries the rest. Pass `since`
  // too so the equity curve reflects the same cutoff as the summary tiles (else they'd disagree).
  // This single sqlite-backed fetch also carries everything the trades table below needs -- no
  // separate request, and critically no Hyperliquid call at all.
  useEffect(() => {
    let cancelled = false;
    getStrategy(summary.strategy, costPct, since)
      .then((d) => {
        if (!cancelled) setDetail(d);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      });
    return () => {
      cancelled = true;
    };
  }, [summary.strategy, costPct, since, refreshKey]);

  const m = detail ?? summary;
  const netGood = m.total_net_pct === null ? null : m.total_net_pct >= 0;

  return (
    <div className="strategy-card">
      <div className="strategy-card__header">
        <div className="strategy-card__title">
          <span className="strategy-card__label">{m.label}</span>
          <button
            className="strategy-card__info-btn"
            aria-label={`About ${m.label}`}
            onClick={() => setShowInfo((s) => !s)}
          >
            ⓘ
          </button>
          {m.direction && <span className="strategy-card__dir">{m.direction}</span>}
        </div>
        <span className="strategy-card__since">
          <span className="strategy-card__accounts">
            {m.active_accounts} {m.active_accounts === 1 ? 'account' : 'accounts'} trading
          </span>
          {m.n_trades > 0 ? `active since ${formatDate(m.active_since)}` : 'no trades yet'}
        </span>
      </div>

      {showInfo && <div className="strategy-card__blurb">{m.blurb}</div>}

      <div className="strategy-card__tiles">
        <StatTile label="Net return" value={formatPctPoints(m.total_net_pct, true)} deltaGood={netGood} />
        <StatTile label="Avg / trade" value={formatPctPoints(m.avg_net_pct, true)} />
        <StatTile label="Win rate" value={formatPct(m.win_rate)} />
        <StatTile label="Profit factor" value={formatRatio(m.profit_factor)} />
        <StatTile label="Max drawdown" value={formatPctPoints(m.max_drawdown_pct)} />
        <StatTile label="Calmar" value={formatRatio(m.calmar)} />
        <StatTile label="Trades" value={String(m.n_trades)} />
      </div>

      <EquityCurve points={detail?.equity_curve ?? []} />

      <div className="strategy-card__txns">
        <button
          className="strategy-card__txns-toggle"
          onClick={() => setShowTrades((s) => !s)}
          aria-expanded={showTrades}
        >
          {showTrades ? '▾' : '▸'} Trades
          <span className="strategy-card__txns-hint">from the detector log · assumed cost</span>
        </button>
        {showTrades && <TradesTable points={detail?.equity_curve ?? []} />}
      </div>
    </div>
  );
}
