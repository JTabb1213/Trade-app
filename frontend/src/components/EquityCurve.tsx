import { useId, useState } from 'react';
import type { EquityPoint } from '../api/strategies';
import { formatPctPoints } from '../format';
import './EquityCurve.css';

type EquityCurveProps = {
  points: EquityPoint[];
  height?: number;
};

// Cumulative net-% equity curve over the trade sequence. Single series, so no legend -- the card
// title says what it is (dataviz skill). x = trade index (equity is a per-trade sequence, not a
// clock); y = cumulative %. Baseline at y=0 is the break-even line.
export function EquityCurve({ points, height = 120 }: EquityCurveProps) {
  const clipId = useId();
  const [hover, setHover] = useState<number | null>(null);

  if (points.length === 0) {
    return <div className="equity-curve equity-curve--empty">no completed trades yet</div>;
  }

  const W = 600; // viewBox width; SVG scales to container via CSS
  const H = height;
  const padX = 8;
  const padY = 10;

  const cums = points.map((p) => p.cum_pct);
  const lo = Math.min(0, ...cums);
  const hi = Math.max(0, ...cums);
  const span = hi - lo || 1;

  // one point -> center it; else spread across the width
  const x = (i: number) => (points.length === 1 ? W / 2 : padX + (i / (points.length - 1)) * (W - 2 * padX));
  const y = (v: number) => padY + (1 - (v - lo) / span) * (H - 2 * padY);
  const yZero = y(0);

  const linePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${x(i).toFixed(2)} ${y(p.cum_pct).toFixed(2)}`).join(' ');
  const areaPath = `${linePath} L ${x(points.length - 1).toFixed(2)} ${yZero.toFixed(2)} L ${x(0).toFixed(2)} ${yZero.toFixed(2)} Z`;

  const last = points[points.length - 1];
  const lastPositive = last.cum_pct >= 0;

  return (
    <div className="equity-curve">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="equity-curve__svg" role="img"
        aria-label={`Cumulative return curve, currently ${formatPctPoints(last.cum_pct, true)}`}>
        <defs>
          <clipPath id={clipId}>
            <rect x="0" y="0" width={W} height={H} />
          </clipPath>
        </defs>
        {/* break-even baseline (recessive) */}
        <line x1="0" x2={W} y1={yZero} y2={yZero} className="equity-curve__baseline" />
        {/* area wash + line */}
        <path d={areaPath} className={`equity-curve__area ${lastPositive ? 'pos' : 'neg'}`} clipPath={`url(#${clipId})`} />
        <path d={linePath} className={`equity-curve__line ${lastPositive ? 'pos' : 'neg'}`} />
        {/* end dot */}
        <circle cx={x(points.length - 1)} cy={y(last.cum_pct)} r={4} className={`equity-curve__dot ${lastPositive ? 'pos' : 'neg'}`} />
        {/* hover hit targets (wide, invisible) + marker */}
        {points.map((_, i) => (
          <rect key={i} x={x(i) - (W / points.length) / 2} y={0} width={W / points.length} height={H}
            className="equity-curve__hit" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
        ))}
        {hover !== null && (
          <circle cx={x(hover)} cy={y(points[hover].cum_pct)} r={4} className="equity-curve__hoverdot" />
        )}
      </svg>
      {hover !== null && (
        <div className="equity-curve__tip" style={{ left: `${(x(hover) / W) * 100}%` }}>
          <div className="equity-curve__tip-sym">{points[hover].symbol ?? `trade ${hover + 1}`}</div>
          <div>trade: {formatPctPoints(points[hover].net_pct, true)}</div>
          <div>cumulative: {formatPctPoints(points[hover].cum_pct, true)}</div>
        </div>
      )}
    </div>
  );
}
