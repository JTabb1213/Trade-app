import { useId, useRef, useState } from 'react';
import './WalletPerformanceChart.css';
import type { SeriesPoint, WalletHistory } from '../api/lookup';
import { formatUSD } from '../format';

// Robinhood-style performance chart. DEFAULT view = "Performance" = HL's deposit-adjusted pnl series
// (external transfers netted out, so the line never jumps on a deposit/withdrawal). Toggle to "Value"
// for the raw account balance (which does step on transfers). Single series -> no legend; colored by
// sign like EquityCurve (series-1 up / critical down). x = real time; zero baseline = break-even.

const WINDOWS: { key: string; label: string }[] = [
  { key: 'day', label: '1D' },
  { key: 'week', label: '1W' },
  { key: 'month', label: '1M' },
  { key: 'allTime', label: 'ALL' },
];

type Mode = 'performance' | 'value';

const W = 600;
const H = 150;
const PADX = 10;
const PADY = 14;

function fmtSignedUSD(n: number): string {
  return `${n > 0 ? '+' : n < 0 ? '−' : ''}${formatUSD(Math.abs(n))}`;
}
function fmtSignedPct(frac: number | null): string {
  if (frac === null || Number.isNaN(frac) || !Number.isFinite(frac)) return '';
  return `${frac > 0 ? '+' : frac < 0 ? '−' : ''}${(Math.abs(frac) * 100).toFixed(2)}%`;
}
function fmtWhen(ts: number, windowKey: string): string {
  const d = new Date(ts);
  if (windowKey === 'day' || windowKey === 'week') {
    return d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }
  return d.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
}

export function WalletPerformanceChart({ history }: { history: WalletHistory }) {
  const [windowKey, setWindowKey] = useState('allTime');
  const [mode, setMode] = useState<Mode>('performance');
  const [hover, setHover] = useState<number | null>(null);
  const clipId = useId();
  const svgRef = useRef<SVGSVGElement | null>(null);

  const win = history.windows[windowKey];
  const av = win?.account_value ?? [];
  const pnl = win?.pnl ?? [];
  const series: SeriesPoint[] = mode === 'performance' ? pnl : av;

  // Headline (per selected window): current value + this window's P&L. pnl[0] == 0 at window open,
  // so pnl[-1] IS the period P&L. Basis for % = value at window start; for allTime that's 0 (baseline
  // before the first deposit), so fall back to net deposited = currentValue - periodPnl.
  const currentValue = av.length ? av[av.length - 1][1] : 0;
  const periodPnl = pnl.length ? pnl[pnl.length - 1][1] : 0;
  const basisStart = av.length ? av[0][1] : 0;
  const basis = basisStart > 1e-9 ? basisStart : currentValue - periodPnl;
  const periodPct = basis > 1e-9 ? periodPnl / basis : null;

  const hasData = series.length >= 2 && (currentValue !== 0 || periodPnl !== 0);

  // geometry
  const t0 = series.length ? series[0][0] : 0;
  const tN = series.length ? series[series.length - 1][0] : 1;
  const tSpan = tN - t0 || 1;
  const vals = series.map((p) => p[1]);
  const lo = mode === 'performance' ? Math.min(0, ...vals) : Math.min(...vals);
  const hi = mode === 'performance' ? Math.max(0, ...vals) : Math.max(...vals);
  const vSpan = hi - lo || 1;
  const xs = series.map((p) => PADX + ((p[0] - t0) / tSpan) * (W - 2 * PADX));
  const y = (v: number) => PADY + (1 - (v - lo) / vSpan) * (H - 2 * PADY);
  const yBase = mode === 'performance' ? y(0) : y(lo);

  const positive = mode === 'performance' ? periodPnl >= 0 : true;
  const cls = positive ? 'pos' : 'neg';

  const linePath = series.map((p, i) => `${i === 0 ? 'M' : 'L'} ${xs[i].toFixed(2)} ${y(p[1]).toFixed(2)}`).join(' ');
  const areaPath = hasData
    ? `${linePath} L ${xs[xs.length - 1].toFixed(2)} ${yBase.toFixed(2)} L ${xs[0].toFixed(2)} ${yBase.toFixed(2)} Z`
    : '';

  function handleMove(e: React.MouseEvent) {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect || xs.length === 0) return;
    const mx = ((e.clientX - rect.left) / rect.width) * W;
    let best = 0;
    let bestD = Infinity;
    for (let i = 0; i < xs.length; i++) {
      const d = Math.abs(xs[i] - mx);
      if (d < bestD) {
        bestD = d;
        best = i;
      }
    }
    setHover(best);
  }

  const hoverVal = hover !== null ? series[hover][1] : null;
  const hoverPct = mode === 'performance' && hover !== null && basis > 1e-9 ? series[hover][1] / basis : null;

  return (
    <div className="wperf">
      <div className="wperf__head">
        <div className="wperf__headline">
          <div className="wperf__value">{formatUSD(currentValue)}</div>
          <div className={`wperf__delta ${periodPnl >= 0 ? 'pos' : 'neg'}`}>
            {fmtSignedUSD(periodPnl)}
            {periodPct !== null && <span className="wperf__delta-pct"> ({fmtSignedPct(periodPct)})</span>}
            <span className="wperf__delta-win"> · {WINDOWS.find((w) => w.key === windowKey)?.label}</span>
          </div>
        </div>
        <div className="wperf__toggle">
          <button className={mode === 'performance' ? 'is-active' : ''} onClick={() => setMode('performance')}>
            Performance
          </button>
          <button className={mode === 'value' ? 'is-active' : ''} onClick={() => setMode('value')}>
            Value
          </button>
        </div>
      </div>

      {mode === 'performance' && (
        <p className="wperf__note">Excludes deposits &amp; withdrawals — pure trading P&amp;L.</p>
      )}

      {hasData ? (
        <>
          <div className="wperf__chart">
            <svg
              ref={svgRef}
              viewBox={`0 0 ${W} ${H}`}
              preserveAspectRatio="none"
              className="wperf__svg"
              role="img"
              aria-label={`${mode} over ${windowKey}, ${fmtSignedUSD(periodPnl)}`}
              onMouseMove={handleMove}
              onMouseLeave={() => setHover(null)}
            >
              <defs>
                <clipPath id={clipId}>
                  <rect x="0" y="0" width={W} height={H} />
                </clipPath>
              </defs>
              {mode === 'performance' && <line x1="0" x2={W} y1={yBase} y2={yBase} className="wperf__baseline" />}
              <path d={areaPath} className={`wperf__area ${cls}`} clipPath={`url(#${clipId})`} />
              <path d={linePath} className={`wperf__line ${cls}`} />
              <circle cx={xs[xs.length - 1]} cy={y(series[series.length - 1][1])} r={4} className={`wperf__dot ${cls}`} />
              {hover !== null && (
                <>
                  <line x1={xs[hover]} x2={xs[hover]} y1={PADY} y2={H - PADY} className="wperf__crosshair" />
                  <circle cx={xs[hover]} cy={y(series[hover][1])} r={4} className="wperf__hoverdot" />
                </>
              )}
            </svg>
            {hover !== null && (
              <div
                className="wperf__tip"
                style={{ left: `${Math.min(92, Math.max(8, (xs[hover] / W) * 100))}%` }}
              >
                <div className="wperf__tip-when">{fmtWhen(series[hover][0], windowKey)}</div>
                <div className="wperf__tip-val">
                  {mode === 'performance' ? 'P&L: ' : 'Value: '}
                  <strong>{mode === 'performance' ? fmtSignedUSD(hoverVal ?? 0) : formatUSD(hoverVal ?? 0)}</strong>
                  {hoverPct !== null && <span className="wperf__tip-pct"> ({fmtSignedPct(hoverPct)})</span>}
                </div>
              </div>
            )}
          </div>
          <div className="wperf__axis">
            <span>{fmtWhen(t0, windowKey)}</span>
            <span>{fmtWhen(tN, windowKey)}</span>
          </div>
        </>
      ) : (
        <div className="wperf__empty">No {windowKey === 'day' ? 'activity today' : 'trading history for this period'}.</div>
      )}

      <div className="wperf__windows">
        {WINDOWS.map((w) => (
          <button
            key={w.key}
            className={windowKey === w.key ? 'is-active' : ''}
            onClick={() => {
              setWindowKey(w.key);
              setHover(null);
            }}
          >
            {w.label}
          </button>
        ))}
      </div>
    </div>
  );
}
