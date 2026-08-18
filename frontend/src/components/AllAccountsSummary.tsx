import { useEffect, useState } from 'react';
import { Sheet } from './Sheet';
import {
  getPortfolioOverview,
  type PortfolioOverview,
  type SubAccountGroup,
} from '../api/mePortfolio';
import './AllAccountsSummary.css';

// AllAccountsSummary — the account-wide "big picture" that used to be the home's "All" scope, moved into the
// account menu. A donut of your strategy accounts (each slice = that account's total $), a legend, and — on
// tapping a slice — a nested popup showing WHERE that account's money sits (Cash / Coins / Perps). The home
// itself is now per-sub-account and action-oriented; this is the read-only overview across all of them.

// Stable-ish categorical palette for the donut slices.
const COLORS = ['#3457ff', '#10a86a', '#f5a623', '#e5484d', '#7c5bff', '#12a5b0', '#e0669a', '#8a8f98'];

function usd2(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

// Sum one money domain across a sub-account's wallets (skips wallets not yet marked live).
function domainSum(g: SubAccountGroup, d: 'cash' | 'coins' | 'perps'): number {
  return g.wallets.reduce((acc, w) => {
    const b = w.breakdown;
    if (!b) return acc;
    return acc + (d === 'cash' ? b.cash : d === 'coins' ? b.spot : b.perp);
  }, 0);
}

function polar(cx: number, cy: number, r: number, deg: number): [number, number] {
  const a = ((deg - 90) * Math.PI) / 180;
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}

// A pie wedge from a0→a1 degrees (clockwise). The donut hole is punched by a center circle drawn over it.
function wedge(cx: number, cy: number, r: number, a0: number, a1: number): string {
  const [x0, y0] = polar(cx, cy, r, a0);
  const [x1, y1] = polar(cx, cy, r, a1);
  const large = a1 - a0 > 180 ? 1 : 0;
  return `M ${cx} ${cy} L ${x0} ${y0} A ${r} ${r} 0 ${large} 1 ${x1} ${y1} Z`;
}

export function AllAccountsSummary({
  open,
  onClose,
  token,
}: {
  open: boolean;
  onClose: () => void;
  token: string;
}) {
  const [ov, setOv] = useState<PortfolioOverview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<SubAccountGroup | null>(null); // slice tapped → breakdown popup

  useEffect(() => {
    if (!open) return;
    let stop = false;
    setOv(null);
    setErr(null);
    setSel(null);
    getPortfolioOverview(token).then(
      (o) => !stop && setOv(o),
      (e) => !stop && setErr(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      stop = true;
    };
  }, [open, token]);

  const groups = ov?.sub_accounts ?? [];
  const funded = groups.filter((g) => (g.value ?? 0) > 0);
  const total = funded.reduce((a, g) => a + (g.value ?? 0), 0);

  // Build donut slices (biggest first, as the backend returns them).
  let cum = 0;
  const slices = funded.map((g, i) => {
    const frac = total > 0 ? (g.value ?? 0) / total : 0;
    const a0 = cum * 360;
    cum += frac;
    const a1 = cum * 360;
    return { g, color: COLORS[i % COLORS.length], a0, a1, frac };
  });

  return (
    <Sheet open={open} onClose={onClose} title="All accounts">
      {err ? (
        <p className="allacct__empty">Couldn’t load: {err}</p>
      ) : ov === null ? (
        <p className="allacct__empty">Loading…</p>
      ) : funded.length === 0 ? (
        <p className="allacct__empty">No funded accounts yet.</p>
      ) : (
        <div className="allacct">
          <div className="allacct__total">
            <span className="allacct__total-label">Total across accounts</span>
            <span className="allacct__total-value">{usd2(total)}</span>
          </div>

          <div className="allacct__donutwrap">
            <svg viewBox="0 0 100 100" className="allacct__donut" role="img" aria-label="Accounts by value">
              {slices.map((s) =>
                s.frac >= 0.9999 ? (
                  <circle
                    key={s.g.id ?? s.g.name}
                    cx="50"
                    cy="50"
                    r="40"
                    fill={s.color}
                    className="allacct__slice"
                    onClick={() => setSel(s.g)}
                  />
                ) : (
                  <path
                    key={s.g.id ?? s.g.name}
                    d={wedge(50, 50, 40, s.a0, s.a1)}
                    fill={s.color}
                    className="allacct__slice"
                    onClick={() => setSel(s.g)}
                  />
                ),
              )}
              {/* donut hole */}
              <circle cx="50" cy="50" r="25" className="allacct__hole" />
            </svg>
          </div>

          <div className="allacct__legend">
            {slices.map((s) => (
              <button
                key={s.g.id ?? s.g.name}
                className="allacct__leg"
                onClick={() => setSel(s.g)}
              >
                <span className="allacct__leg-dot" style={{ background: s.color }} />
                <span className="allacct__leg-name">{s.g.name || 'Book'}</span>
                <span className="allacct__leg-pct">{(s.frac * 100).toFixed(1)}%</span>
                <span className="allacct__leg-val">{usd2(s.g.value)}</span>
                <span className="allacct__leg-caret">›</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* nested popup: where this account's money sits */}
      <Sheet open={sel !== null} onClose={() => setSel(null)} title={sel?.name || 'Account'}>
        {sel && (
          <div className="allacct__detail">
            <div className="allacct__detail-total">{usd2(sel.value)}</div>
            {(['cash', 'coins', 'perps'] as const).map((d) => (
              <div key={d} className="allacct__drow">
                <span className="allacct__drow-k">
                  {d === 'cash' ? 'Cash' : d === 'coins' ? 'Coins' : 'Perps'}
                </span>
                <span className="allacct__drow-v">{usd2(domainSum(sel, d))}</span>
              </div>
            ))}
            <p className="allacct__detail-note">
              Sending, receiving and funding for each account are coming to the home tab.
            </p>
          </div>
        )}
      </Sheet>
    </Sheet>
  );
}
