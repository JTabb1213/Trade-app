import type { ActivityTotals, RoundTrip, Transfer } from '../api/activity';
import { StatTile } from './StatTile';
import './Activity.css';

// ActivityTables — the shared, presentational tables for REAL trading activity. Used by both the
// Wallet Lookup tab (an address) and the Strategies tab drill-down (a strategy's live accounts).
// Purely display: parents fetch, these render.

// Money with per-column precision: fees/funding are sub-cent, so a flat 2-dp formatter would show
// everything as "$0.00". `dp` picks the resolution; `signed` prefixes + on positives.
function money(n: number | null | undefined, dp = 2, signed = false): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  return `${sign}$${Math.abs(n).toFixed(dp)}`;
}

function price(n: number | null): string {
  if (n === null || Number.isNaN(n)) return '—';
  return n.toLocaleString(undefined, { maximumFractionDigits: Math.abs(n) < 10 ? 4 : 2 });
}

function when(ms: number | null): string {
  if (!ms) return '—';
  const d = new Date(ms);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  });
}

// good/bad tint for a P&L-like value (positive = good). undefined at 0 (no direction).
function pnlClass(n: number | null | undefined): string {
  if (n === null || n === undefined || n === 0) return '';
  return n > 0 ? 'good' : 'bad';
}

// All-in P&L: for an OPEN position, realized (fees/funding) + the live unrealized (mark-to-market); for a
// closed trade unrealized is absent, so it's just net_pnl. This is the ONE number the position view shows.
function allIn(t: RoundTrip): number | null {
  if (t.net_pnl === null) return null;
  return t.net_pnl + (t.unrealized_pnl ?? 0);
}
// Percent P&L over the position's cost basis (entry price × size). `useAllIn` picks the all-in vs realized.
function pctPnl(t: RoundTrip, useAllIn = false): number | null {
  const p = useAllIn ? allIn(t) : t.net_pnl;
  if (p === null || t.entry_px === null || !t.size) return null;
  const notional = t.entry_px * t.size;
  return notional > 0 ? p / notional : null;
}
function pctStr(p: number | null): string {
  if (p === null || Number.isNaN(p)) return '—';
  return `${p > 0 ? '+' : p < 0 ? '−' : ''}${(Math.abs(p) * 100).toFixed(2)}%`;
}
function levStr(t: RoundTrip): string {
  return t.leverage != null ? `${t.leverage}×` : '—';
}

export function ActivitySummary({ totals }: { totals: ActivityTotals }) {
  return (
    <div className="activity__summary">
      <StatTile label="Trades" value={String(totals.n_trades)} />
      <StatTile label="Gross P&L" value={money(totals.gross_pnl, 2, true)} deltaGood={totals.gross_pnl >= 0} />
      <StatTile label="Fees paid" value={money(totals.fees, 4)} />
      <StatTile
        label="Funding"
        value={money(totals.funding, 4, true)}
        deltaGood={totals.funding === 0 ? null : totals.funding > 0}
      />
      <StatTile label="Net P&L" value={money(totals.net_pnl, 2, true)} deltaGood={totals.net_pnl >= 0} />
    </div>
  );
}

// `position` = the OPEN-position view (Wallets/chart page): adds Value (notional), Lev and Unreal columns and
// shows the ALL-IN Net P&L (realized + unrealized). Off = the closed trade-history table (realized only).
export function RoundTripsTable({
  trips,
  emptyText = 'No trades yet.',
  position = false,
}: {
  trips: RoundTrip[];
  emptyText?: string;
  position?: boolean;
}) {
  if (trips.length === 0) return <p className="activity__empty">{emptyText}</p>;
  const net = (t: RoundTrip) => (position ? allIn(t) : t.net_pnl);
  return (
    <>
      {/* wide screens: the full table */}
      <div className="activity__scroll activity__scroll--trips">
        <table className="activity__table">
          <thead>
            <tr>
              <th>Closed</th>
              <th>Coin</th>
              <th>Dir</th>
              <th className="num">Size</th>
              {position && <th className="num">Value</th>}
              {position && <th className="num">Lev</th>}
              <th className="num">Entry</th>
              {position ? <th className="num">Mark</th> : <th className="num">Exit</th>}
              <th className="num">Gross</th>
              <th className="num">Entry fee</th>
              <th className="num">Exit fee</th>
              <th className="num">Funding</th>
              {position && <th className="num">Unreal</th>}
              <th className="num">Net P&L</th>
              <th className="num">% P&L</th>
            </tr>
          </thead>
          <tbody>
            {trips.map((t, i) => {
              const p = pctPnl(t, position);
              const n = net(t);
              return (
                <tr key={`${t.coin_full}-${t.open_time}-${i}`}>
                  <td>
                    {t.status === 'open' ? <span className="activity__badge">OPEN</span> : when(t.close_time)}
                  </td>
                  <td className="activity__coin">{t.coin}</td>
                  <td>
                    <span className={`activity__dir activity__dir--${t.direction}`}>{t.direction}</span>
                  </td>
                  <td className="num">{t.size}</td>
                  {position && <td className="num">{money(t.notional ?? null, 2)}</td>}
                  {position && <td className="num activity__muted">{levStr(t)}</td>}
                  <td className="num">{price(t.entry_px)}</td>
                  {position ? (
                    <td className="num">{price(t.mark_px ?? null)}</td>
                  ) : (
                    <td className="num">{price(t.exit_px)}</td>
                  )}
                  <td className={`num ${pnlClass(t.gross_pnl)}`}>{money(t.gross_pnl, 2, true)}</td>
                  <td className="num activity__muted">{money(t.entry_fee, 4)}</td>
                  <td className="num activity__muted">{money(t.exit_fee, 4)}</td>
                  <td className={`num ${pnlClass(t.funding)}`}>{money(t.funding, 4, true)}</td>
                  {position && (
                    <td className={`num ${pnlClass(t.unrealized_pnl)}`}>{money(t.unrealized_pnl ?? null, 4, true)}</td>
                  )}
                  <td className={`num ${pnlClass(n)}`}>{money(n, 2, true)}</td>
                  <td className={`num activity__pct ${pnlClass(p)}`}>{pctStr(p)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* phones: a tappable list (coin · dir · %P&L); expand for the full breakdown */}
      <div className="activity__triplist">
        {trips.map((t, i) => {
          const p = pctPnl(t, position);
          const n = net(t);
          return (
            <details className="triprow" key={`m-${t.coin_full}-${t.open_time}-${i}`}>
              <summary className="triprow__sum">
                <span className="triprow__lead">
                  <span className="triprow__coin">
                    {t.coin}
                    <span className={`activity__dir activity__dir--${t.direction}`}>{t.direction}</span>
                  </span>
                  <span className="triprow__when">
                    {t.status === 'open' ? <span className="activity__badge">OPEN</span> : when(t.close_time)}
                  </span>
                </span>
                <span className={`triprow__pct ${pnlClass(p)}`}>{pctStr(p)}</span>
                <span className="triprow__chev" aria-hidden="true">›</span>
              </summary>
              <div className="triprow__detail">
                <div><span className="triprow__k">Size</span><span>{t.size}</span></div>
                {position && <div><span className="triprow__k">Value</span><span>{money(t.notional ?? null, 2)}</span></div>}
                {position && <div><span className="triprow__k">Leverage</span><span>{levStr(t)}</span></div>}
                <div><span className="triprow__k">Entry</span><span>{price(t.entry_px)}</span></div>
                <div><span className="triprow__k">{position ? 'Mark' : 'Exit'}</span><span>{price(position ? (t.mark_px ?? null) : t.exit_px)}</span></div>
                {position && <div><span className="triprow__k">Unrealized</span><span className={pnlClass(t.unrealized_pnl)}>{money(t.unrealized_pnl ?? null, 4, true)}</span></div>}
                <div><span className="triprow__k">Fees</span><span className="activity__muted">{money(t.entry_fee + t.exit_fee, 4)}</span></div>
                <div><span className="triprow__k">Funding</span><span className={pnlClass(t.funding)}>{money(t.funding, 4, true)}</span></div>
                <div><span className="triprow__k">Net P&L</span><span className={pnlClass(n)}>{money(n, 2, true)}</span></div>
              </div>
            </details>
          );
        })}
      </div>
    </>
  );
}

// In / Out / Internal chip for a ledger row.
function flow(t: Transfer): { label: string; cls: string } {
  if (!t.signed) return { label: 'internal', cls: 'activity__flow--internal' };
  return t.usdc >= 0
    ? { label: 'in', cls: 'activity__flow--in' }
    : { label: 'out', cls: 'activity__flow--out' };
}

export function TransfersTable({ transfers }: { transfers: Transfer[] }) {
  if (transfers.length === 0) return <p className="activity__empty">No deposits, withdrawals or transfers.</p>;
  return (
    <div className="activity__scroll">
      <table className="activity__table">
        <thead>
          <tr>
            <th>When</th>
            <th>Activity</th>
            <th></th>
            <th className="num">Amount</th>
            <th>Detail</th>
          </tr>
        </thead>
        <tbody>
          {transfers.map((t, i) => {
            const f = flow(t);
            return (
              <tr key={`${t.time}-${i}`}>
                <td>{when(t.time)}</td>
                <td>{t.label}</td>
                <td>
                  <span className={`activity__flow ${f.cls}`}>{f.label}</span>
                </td>
                <td className="num">{money(t.usdc, 2, t.signed)}</td>
                <td className="activity__muted">{t.detail ?? ''}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
