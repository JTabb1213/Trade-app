import { useEffect, useId, useRef, useState } from 'react';
import './PortfolioTab.css';
import { loadSession, type Session } from '../api/auth';
import { hasOwnerKey, hasSecretPhrase } from '../keystore/session';
import { AuthGate } from './AuthGate';
import { AddStrategyAccountSheet } from './AddStrategyAccountSheet';
import { SecuritySheet } from './SecuritySheet';
import { Sheet } from './Sheet';
import { DomainActions } from './DomainActions';
import { PortfolioOnboard } from './PortfolioOnboard';
import { closePosition } from '../api/wallets';
import {
  getPortfolioOverview,
  getPortfolioHoldings,
  getPortfolioPnl,
  type Holding,
  type PortfolioPnl,
  type PortfolioRange,
  type PortfolioOverview,
  type WalletValue,
} from '../api/mePortfolio';
import { fetchSymbols } from '../api/candles';

// PortfolioTab — the logged-in "home". Sub-account-centric and WALLET-FREE by design (wallets live in the
// Wallets tab): here you see money by DOMAIN. A sub-account switcher is the page's top bar; the hero shows
// the scoped total + a 24h deposit-adjusted P&L; Cash / Coins / Perps cards show WHERE the money sits and
// are CLICKABLE — tapping one drills into that domain. The Perps drill-down carries a real performance chart
// from HL's deposit-adjusted pnlHistory (cached locally — no per-click HL call). There is deliberately NO
// blended cross-venue value curve on the home: a single accurate per-venue chart beats one that pretends to
// a precision it can't have across venues/networks.

const RANGES: PortfolioRange[] = ['1D', '1W', '1M', '1Y', 'ALL'];
const OVERVIEW_POLL_MS = 30_000;

type Domain = 'cash' | 'coins' | 'perps';
const DOMAINS: { key: Domain; label: string }[] = [
  { key: 'cash', label: 'Cash' },
  { key: 'coins', label: 'Coins' },
  { key: 'perps', label: 'Perps' },
];

function usd2(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
function signedUsd2(n: number): string {
  return `${n > 0 ? '+' : n < 0 ? '−' : ''}${usd2(Math.abs(n))}`;
}
function signedPct(frac: number | null): string {
  if (frac === null || Number.isNaN(frac) || !Number.isFinite(frac)) return '';
  return `${frac > 0 ? '+' : frac < 0 ? '−' : ''}${(Math.abs(frac) * 100).toFixed(2)}%`;
}
function fmtWhen(ts: number, range: PortfolioRange): string {
  const d = new Date(ts);
  if (range === '1D' || range === '1W') {
    return d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }
  return d.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
}

// Sum a domain across a scope's wallets, reading each wallet's cash/spot/perp breakdown (skipping ones not
// marked live yet rather than counting them as $0).
function sumDomain(wallets: WalletValue[], d: Domain): number {
  return wallets.reduce((acc, w) => {
    const b = w.breakdown;
    if (!b) return acc;
    return acc + (d === 'cash' ? b.cash : d === 'coins' ? b.spot : b.perp);
  }, 0);
}

// USD mid-transfer on the Arbitrum<->HL bridge, across a scope's wallets — a Deposit/Withdraw that hasn't
// landed yet. Not part of sumDomain('cash') above (that's "available now"); this is the "+ in transit" note.
function sumPending(wallets: WalletValue[]): number {
  return wallets.reduce((acc, w) => acc + (w.pending_cash ?? 0), 0);
}

// ---- session gate ----
export function PortfolioTab({ onOpenAsset }: { onOpenAsset?: (canonical: string) => void }) {
  const [session, setSession] = useState<Session | null>(() => loadSession());
  if (!session) {
    return (
      <div className="pf">
        <AuthGate onAuthenticated={setSession} />
      </div>
    );
  }
  if (session.offline) {
    return (
      <div className="pf">
        <p className="pf__empty">
          Your portfolio needs a connection to the server — you’re offline right now. Reconnect to see live
          values.
        </p>
      </div>
    );
  }
  return <PortfolioInner token={session.token} username={session.username} onOpenAsset={onOpenAsset} />;
}

function PortfolioInner({
  token,
  username,
  onOpenAsset,
}: {
  token: string;
  username: string;
  onOpenAsset?: (canonical: string) => void;
}) {
  const [overview, setOverview] = useState<PortfolioOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeSub, setActiveSub] = useState<number | null>(null); // null → default to the first book
  const [openDomain, setOpenDomain] = useState<Domain | null>(null);
  const [addStratOpen, setAddStratOpen] = useState(false);
  const [bump, setBump] = useState(0);
  const [voDismissed, setVoDismissed] = useState(false);
  const [secOpen, setSecOpen] = useState(false);

  useEffect(() => {
    let stop = false;
    const load = () =>
      getPortfolioOverview(token).then(
        (o) => !stop && setOverview(o),
        (e) => !stop && setError(e instanceof Error ? e.message : String(e)),
      );
    load();
    const id = window.setInterval(load, OVERVIEW_POLL_MS);
    return () => {
      stop = true;
      window.clearInterval(id);
    };
  }, [token, bump]);

  const subs = overview?.sub_accounts ?? [];
  const allWallets = subs.flatMap((s) => s.wallets);

  const hasPhrase = hasSecretPhrase(username);
  const signable = hasPhrase || allWallets.some((w) => !!w.address && hasOwnerKey(w.address));
  const viewOnly = overview !== null && allWallets.length > 0 && !signable;

  // The home is per-sub-account now (the account-wide "All" view moved to the account menu). Default to the
  // first book until the user picks another; if the active one vanishes, fall back to the first.
  const effectiveSub = subs.some((s) => s.id === activeSub) ? activeSub : subs[0]?.id ?? null;
  const activeGroup = subs.find((s) => s.id === effectiveSub) ?? null;
  const scopeWallets = activeGroup?.wallets ?? [];
  const scopeValue = activeGroup?.value ?? null;
  const scopeLabel = activeGroup?.name || 'Account';

  const loading = overview === null && !error;
  const noWallets = overview !== null && allWallets.length === 0;
  const noData = overview !== null && overview.total === null && allWallets.length > 0;

  const scopeAddresses = scopeWallets
    .map((w) => w.address)
    .filter((a): a is string => !!a);

  // Per-wallet perp-account value (the Perps tile number) — the "must fund first before enabling trading" gate.
  const perpValueByAddress: Record<string, number> = {};
  for (const w of scopeWallets) {
    if (w.address) perpValueByAddress[w.address.toLowerCase()] = w.breakdown?.perp ?? 0;
  }

  // ---- domain drill-down ----
  if (openDomain) {
    return (
      <div className="pf">
        <DomainView
          domain={openDomain}
          scopeLabel={scopeLabel}
          domainTotal={sumDomain(scopeWallets, openDomain)}
          addresses={scopeAddresses}
          token={token}
          onBack={() => setOpenDomain(null)}
          onOpenAsset={onOpenAsset}
          onRefresh={() => setBump((b) => b + 1)}
          perpValueByAddress={perpValueByAddress}
        />
      </div>
    );
  }

  return (
    <div className="pf">
      {error && <div className="pf__error">{error}</div>}

      {viewOnly && (
        <div className="pf__viewonly">
          <span className="pf__viewonly-text">
            <strong>View-only</strong> · the keys for these wallets aren’t on this device.
          </span>
          <button className="pf__viewonly-btn" onClick={() => setSecOpen(true)}>
            Add keys
          </button>
        </div>
      )}

      {subs.length > 0 && (
        <div className="pf__subbar">
          {subs.map((s) => (
            <button
              key={s.id ?? s.name}
              className={`pf__sa${effectiveSub === s.id ? ' is-active' : ''}`}
              onClick={() => setActiveSub(s.id)}
            >
              {s.name || 'Book'}
            </button>
          ))}
          <button className="pf__sa pf__sa--add" onClick={() => setAddStratOpen(true)}>
            ＋ New
          </button>
        </div>
      )}

      <div className="pf__hero">
        <div className="pf__hero-label">{scopeLabel} value</div>
        <div className="pf__hero-value">{loading ? '…' : usd2(scopeValue ?? 0)}</div>
        {!loading && noData && <div className="pf__hero-sync">Syncing balances…</div>}
      </div>

      {loading ? (
        <p className="pf__empty">Loading…</p>
      ) : noWallets ? (
        <PortfolioOnboard token={token} username={username} onDone={() => setBump((b) => b + 1)} />
      ) : (
        <div className="pf__domains">
          {DOMAINS.map((d) => {
            const pending = d.key === 'cash' ? sumPending(scopeWallets) : 0;
            return (
              <button key={d.key} className="pf__domain" onClick={() => setOpenDomain(d.key)}>
                <span className="pf__domain-k">
                  {d.label}
                  <span className="pf__domain-caret">›</span>
                </span>
                <span className="pf__domain-v">{usd2(sumDomain(scopeWallets, d.key))}</span>
                {pending > 0 && (
                  <span className="pf__domain-pending">+{usd2(pending)} pending</span>
                )}
              </button>
            );
          })}
        </div>
      )}

      <AddStrategyAccountSheet
        open={addStratOpen}
        onClose={() => setAddStratOpen(false)}
        token={token}
        username={username}
        onCreated={() => setBump((b) => b + 1)}
      />

      <Sheet open={viewOnly && !voDismissed} onClose={() => setVoDismissed(true)} title="View-only mode">
        <div className="pf__vo">
          <p className="pf__vo-body">
            Your wallets are saved to this account, but their keys aren’t on this device. Import your secret
            phrase or a private key to unlock full access — trading, transfers and withdrawals — or keep
            browsing in view-only mode.
          </p>
          <button
            className="pf__vo-primary"
            onClick={() => {
              setVoDismissed(true);
              setSecOpen(true);
            }}
          >
            Add keys or phrase
          </button>
          <button className="pf__vo-ghost" onClick={() => setVoDismissed(true)}>
            Continue in view-only
          </button>
        </div>
      </Sheet>

      <SecuritySheet
        open={secOpen}
        onClose={() => {
          setSecOpen(false);
          setBump((b) => b + 1);
        }}
      />
    </div>
  );
}

// A holding line tagged with the wallet it belongs to (so a perp row can be closed on the right wallet).
type HoldingLine = Holding & { wallet_id: number };

// Split a Markets `hl` id ("xyz:US500", "BTC") into the (dex, coin) HL's order/close endpoints expect.
function dexAndCoin(hl: string): { dex: string; coin: string } {
  const i = hl.indexOf(':');
  return i === -1 ? { dex: '', coin: hl } : { dex: hl.slice(0, i), coin: hl.slice(i + 1) };
}

// An aggregated per-asset row for a domain (summed across the scope's wallets; perps stay per-wallet so they
// can be closed individually).
type DomainRow = {
  key: string;
  asset: string; // 'USDC' for cash/collateral, bare ticker otherwise
  label: string; // display: asset, or a cash location
  sub: string | null; // secondary line (direction·size for perps, location for cash)
  value: number | null; // $ contribution to the domain total (perps: uPnL)
  clickable: boolean; // a coin/perp with a matching Markets symbol
  isPerp?: boolean; // a perp position row → value is all-in P&L, and the value cell is a $ / % / price toggle
  price?: number | null; // live mark (perps + coins)
  costBasis?: number; // Σ entry × |size| (perps), for the % P&L view
  netSize?: number; // net signed size across wallets (perps)
  notional?: number; // Σ position value (perps), for the sub-line
  leverage?: number | null; // the position's leverage (perps)
  walletId?: number; // perps: the wallet holding this position (for closing)
};

// Fold this scope's holding lines for one domain into per-asset rows. Coins group by ticker; perp positions
// group by ticker (netting size + uPnL, carrying price + cost basis for the value toggle); perp collateral +
// cash group by location.
function domainRows(lines: HoldingLine[], domain: Domain, chartable: Set<string>): DomainRow[] {
  const rows = new Map<string, DomainRow>();

  for (const l of lines) {
    if (l.domain !== domain) continue;
    if (domain === 'coins') {
      const r =
        rows.get(l.asset) ??
        ({ key: l.asset, asset: l.asset, label: l.asset, sub: null,
           clickable: chartable.has(l.asset), value: 0, price: null } as DomainRow);
      r.value = (r.value ?? 0) + (l.value ?? 0);
      if (l.price != null) r.price = l.price;
      rows.set(l.asset, r);
    } else if (domain === 'perps' && l.kind === 'perp') {
      const size = l.quantity ?? 0;
      // Key per (wallet, asset) — HL nets to one position per asset per wallet, so this is one closeable
      // position; two wallets holding the same coin show as two rows (each closeable on its own wallet).
      const key = `${l.wallet_id}:${l.asset}`;
      const r =
        rows.get(key) ??
        ({ key, asset: l.asset, label: l.asset, sub: null, walletId: l.wallet_id,
           clickable: chartable.has(l.asset), value: 0, isPerp: true, price: null,
           costBasis: 0, netSize: 0, notional: 0, leverage: null } as DomainRow);
      r.value = (r.value ?? 0) + (l.value ?? 0); // all-in P&L
      r.costBasis = (r.costBasis ?? 0) + (l.cost_basis ?? Math.abs(size) * (l.entry_price ?? 0));
      r.netSize = (r.netSize ?? 0) + size;
      r.notional = (r.notional ?? 0) + (l.notional ?? 0);
      if (l.leverage != null) r.leverage = l.leverage;
      if (l.price != null) r.price = l.price;
      rows.set(key, r);
    } else {
      // cash lines, and perp collateral (kind 'cash' under the perps domain)
      const loc = l.location ?? 'USDC';
      const key = `cash:${loc}`;
      const r =
        rows.get(key) ??
        ({ key, asset: 'USDC', label: loc, sub: null, clickable: false, value: 0 } as DomainRow);
      r.value = (r.value ?? 0) + (l.value ?? 0);
      rows.set(key, r);
    }
  }

  for (const r of rows.values()) {
    if (r.isPerp) {
      const net = r.netSize ?? 0;
      const notl = r.notional ? ` · ${usd2(r.notional)}` : '';
      const lev = r.leverage ? ` · ${r.leverage}×` : '';
      r.sub = `${net >= 0 ? 'long' : 'short'} · ${Math.abs(net)}${notl}${lev}`;
    }
  }
  return [...rows.values()].sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
}

// The value cell can show three things for a perp position; tapping it cycles them.
type ValueMode = 'pnl$' | 'pnl%' | 'price';
const nextMode = (m: ValueMode): ValueMode => (m === 'pnl$' ? 'pnl%' : m === 'pnl%' ? 'price' : 'pnl$');

function fmtPrice(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '—';
  if (n >= 1000) return `$${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(4)}`;
  return `$${n.toPrecision(3)}`;
}

function pnlCls(v: number | null | undefined): string {
  return v && v > 0 ? 'pos' : v && v < 0 ? 'neg' : '';
}

// What a perp row's value cell shows in the current mode: $ uPnL (signed/colored), % of cost basis
// (signed/colored), or the live mark price (neutral).
function perpDisplay(r: DomainRow, mode: ValueMode): { text: string; cls: string } {
  if (mode === 'price') return { text: fmtPrice(r.price), cls: '' };
  if (mode === 'pnl%') {
    const pct = r.costBasis ? (r.value ?? 0) / r.costBasis : null;
    return { text: pct === null ? '—' : signedPct(pct), cls: pnlCls(r.value) };
  }
  return { text: signedUsd2(r.value ?? 0), cls: pnlCls(r.value) };
}

// ---- a single domain (Cash / Coins / Perps): total + (Perps) performance chart + per-asset holdings ----
function DomainView({
  domain,
  scopeLabel,
  domainTotal,
  addresses,
  token,
  onBack,
  onOpenAsset,
  onRefresh,
  perpValueByAddress,
}: {
  domain: Domain;
  scopeLabel: string;
  domainTotal: number;
  addresses: string[];
  token: string;
  onBack: () => void;
  onOpenAsset?: (canonical: string) => void;
  onRefresh: () => void;
  perpValueByAddress: Record<string, number>;
}) {
  const domLabel = DOMAINS.find((d) => d.key === domain)?.label ?? domain;
  const addrKey = addresses.join(',');
  const [lines, setLines] = useState<HoldingLine[] | null>(null);
  const [chartable, setChartable] = useState<Set<string>>(new Set());
  const [symbolHl, setSymbolHl] = useState<Record<string, string>>({}); // canonical → HL id, for closing perps
  const [mode, setMode] = useState<ValueMode>('pnl$'); // perp value cell: $ P&L / % P&L / price
  const [refreshTick, setRefreshTick] = useState(0); // bump to re-read holdings (e.g. after closing a position)
  const [closing, setClosing] = useState<DomainRow | null>(null); // perp row awaiting close confirm
  const [closeBusy, setCloseBusy] = useState(false);
  const [closeErr, setCloseErr] = useState<string | null>(null);

  useEffect(() => {
    let stop = false;
    const inScope = new Set(addrKey ? addrKey.toLowerCase().split(',') : []);
    getPortfolioHoldings(token).then((r) => {
      if (stop) return;
      const flat = r.wallets
        .filter((w) => w.address && inScope.has(w.address.toLowerCase()))
        .flatMap((w) => w.holdings.map((h) => ({ ...h, wallet_id: w.wallet_id })));
      setLines(flat);
    }, () => !stop && setLines([]));
    fetchSymbols().then(
      (r) => {
        if (stop) return;
        setChartable(new Set(r.symbols.map((s) => s.canonical)));
        setSymbolHl(Object.fromEntries(r.symbols.map((s) => [s.canonical, s.hl])));
      },
      () => {},
    );
    return () => {
      stop = true;
    };
  }, [token, addrKey, refreshTick]);

  async function doClose() {
    if (!closing || closing.walletId == null) return;
    setCloseBusy(true);
    setCloseErr(null);
    try {
      const hlId = symbolHl[closing.asset];
      const { dex, coin } = hlId ? dexAndCoin(hlId) : { dex: '', coin: closing.asset };
      await closePosition(token, closing.walletId, { dex, coin });
      setClosing(null);
      setRefreshTick((t) => t + 1); // re-read this view's holdings (the close route already reconciled)
      onRefresh(); // and the parent overview (hero + tiles)
    } catch (e) {
      setCloseErr(e instanceof Error ? e.message : String(e));
    } finally {
      setCloseBusy(false);
    }
  }

  const rows = lines ? domainRows(lines, domain, chartable) : [];

  return (
    <>
      <div className="pf__detail-head">
        <button className="pf__back" onClick={onBack}>
          ← {scopeLabel}
        </button>
        <span className="pf__detail-name">{domLabel}</span>
      </div>

      <div className="pf__hero">
        <div className="pf__hero-label">{domLabel}</div>
        <div className="pf__hero-value">{usd2(domainTotal)}</div>
      </div>

      {(domain === 'cash' || domain === 'perps') && (
        <DomainActions
          domain={domain}
          addresses={addresses}
          token={token}
          onRefresh={onRefresh}
          perpValueByAddress={perpValueByAddress}
        />
      )}

      {domain === 'perps' && <PerpsChart token={token} />}

      <div className="pf__holdings">
        <div className="pf__holdings-head">
          Holdings
          {rows.some((r) => r.isPerp) && (
            <span className="pf__holdings-hint">tap a P&L to switch $ · % · price</span>
          )}
        </div>
        {lines === null ? (
          <p className="pf__empty">Loading holdings…</p>
        ) : rows.length === 0 ? (
          <p className="pf__empty">Nothing in {domLabel.toLowerCase()} right now.</p>
        ) : (
          rows.map((r) => {
            const navigate = r.clickable && onOpenAsset ? () => onOpenAsset(r.asset) : undefined;
            const disp = r.isPerp ? perpDisplay(r, mode) : { text: usd2(r.value), cls: '' };
            return (
              <div
                key={r.key}
                className={`pf__hrow${navigate ? ' pf__hrow--btn' : ''}`}
                role={navigate ? 'button' : undefined}
                tabIndex={navigate ? 0 : undefined}
                onClick={navigate}
                onKeyDown={
                  navigate
                    ? (e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          navigate();
                        }
                      }
                    : undefined
                }
              >
                <span className="pf__hrow-lead">
                  <span className="pf__hrow-asset">{r.label}</span>
                  {r.sub && <span className="pf__hrow-sub">{r.sub}</span>}
                </span>
                <span className="pf__hrow-right">
                  {r.isPerp ? (
                    <button
                      type="button"
                      className={`pf__hrow-val pf__hrow-toggle ${disp.cls}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        setMode(nextMode);
                      }}
                      title="Tap to switch: $ P&L · % P&L · price"
                    >
                      {disp.text}
                    </button>
                  ) : (
                    <span className={`pf__hrow-val ${disp.cls}`}>{disp.text}</span>
                  )}
                  {r.isPerp && r.walletId != null && (
                    <button
                      type="button"
                      className="pf__hrow-close"
                      onClick={(e) => {
                        e.stopPropagation();
                        setCloseErr(null);
                        setClosing(r);
                      }}
                      title={`Close ${r.asset} position`}
                    >
                      Close
                    </button>
                  )}
                  {navigate && <span className="pf__hrow-caret">›</span>}
                </span>
              </div>
            );
          })
        )}
      </div>

      <Sheet open={!!closing} onClose={() => !closeBusy && setClosing(null)} title="Close position">
        {closing && (
          <div className="pf__close">
            <p className="pf__close-body">
              Close your <strong>{closing.sub ?? 'position'}</strong> in <strong>{closing.asset}</strong> at
              market price (≤2% slippage)? This places a reduce-only order right now.
            </p>
            {closeErr && <div className="pf__close-err">{closeErr}</div>}
            <button className="pf__close-danger" onClick={doClose} disabled={closeBusy}>
              {closeBusy ? 'Closing…' : `Close ${closing.asset} position`}
            </button>
            <button className="pf__close-cancel" onClick={() => setClosing(null)} disabled={closeBusy}>
              Cancel
            </button>
          </div>
        )}
      </Sheet>
    </>
  );
}

// ---- the Perps performance chart: HL's deposit-adjusted pnl (cached), with range toggles ----
function PerpsChart({ token }: { token: string }) {
  const [range, setRange] = useState<PortfolioRange>('1M');
  const [pnl, setPnl] = useState<PortfolioPnl | null>(null);

  useEffect(() => {
    let stop = false;
    setPnl(null);
    getPortfolioPnl(token, range, 'perp').then((p) => !stop && setPnl(p), () => {});
    return () => {
      stop = true;
    };
  }, [token, range]);

  const pts = pnl?.points ?? [];
  const last = pts.length ? pts[pts.length - 1][1] : null;
  const positive = (last ?? 0) >= 0;

  return (
    <div className="pf__pnl">
      <div className="pf__pnl-head">
        Perps performance <span className="pf__pnl-note">deposit-adjusted</span>
      </div>
      <TotalChart points={pts} range={range} positive={positive} loading={pnl === null} valueLabel="P&L" />
      <div className="pf__ranges">
        {RANGES.map((r) => (
          <button key={r} className={range === r ? 'is-active' : ''} onClick={() => setRange(r)}>
            {r}
          </button>
        ))}
      </div>
    </div>
  );
}

// ---- the line/area chart (single series). Used for the Perps P&L; values can be negative. ----
const W = 600;
const H = 160;
const PADX = 10;
const PADY = 16;

function TotalChart({
  points,
  range,
  positive,
  loading,
  valueLabel,
}: {
  points: [number, number][];
  range: PortfolioRange;
  positive: boolean;
  loading: boolean;
  valueLabel?: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const clipId = useId();
  const svgRef = useRef<SVGSVGElement | null>(null);

  if (loading) return <div className="pf__chart-empty">Loading…</div>;
  if (points.length < 2) return <div className="pf__chart-empty">Not enough history for this range yet.</div>;

  const t0 = points[0][0];
  const tN = points[points.length - 1][0];
  const tSpan = tN - t0 || 1;
  const vals = points.map((p) => p[1]);
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const vSpan = hi - lo || 1;
  const xs = points.map((p) => PADX + ((p[0] - t0) / tSpan) * (W - 2 * PADX));
  const y = (v: number) => PADY + (1 - (v - lo) / vSpan) * (H - 2 * PADY);
  const yBase = y(lo);
  const cls = positive ? 'pos' : 'neg';

  const linePath = points
    .map((p, i) => `${i === 0 ? 'M' : 'L'} ${xs[i].toFixed(2)} ${y(p[1]).toFixed(2)}`)
    .join(' ');
  const areaPath = `${linePath} L ${xs[xs.length - 1].toFixed(2)} ${yBase.toFixed(2)} L ${xs[0].toFixed(
    2,
  )} ${yBase.toFixed(2)} Z`;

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

  const money = (n: number) => `${n < 0 ? '−' : ''}$${Math.abs(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  return (
    <div className="pf__chart">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        className="pf__svg"
        role="img"
        aria-label={`${valueLabel ?? 'Value'} over ${range}`}
        onMouseMove={handleMove}
        onMouseLeave={() => setHover(null)}
      >
        <defs>
          <clipPath id={clipId}>
            <rect x="0" y="0" width={W} height={H} />
          </clipPath>
        </defs>
        <path d={areaPath} className={`pf__area ${cls}`} clipPath={`url(#${clipId})`} />
        <path d={linePath} className={`pf__line ${cls}`} />
        <circle cx={xs[xs.length - 1]} cy={y(points[points.length - 1][1])} r={4} className={`pf__dot ${cls}`} />
        {hover !== null && (
          <>
            <line x1={xs[hover]} x2={xs[hover]} y1={PADY} y2={H - PADY} className="pf__crosshair" />
            <circle cx={xs[hover]} cy={y(points[hover][1])} r={4} className="pf__hoverdot" />
          </>
        )}
      </svg>
      {hover !== null && (
        <div
          className="pf__tip"
          style={{ left: `${Math.min(92, Math.max(8, (xs[hover] / W) * 100))}%` }}
        >
          <div className="pf__tip-when">{fmtWhen(points[hover][0], range)}</div>
          <div className="pf__tip-val">
            <strong>{money(points[hover][1])}</strong>
          </div>
        </div>
      )}
      <div className="pf__axis">
        <span>{fmtWhen(t0, range)}</span>
        <span>{fmtWhen(tN, range)}</span>
      </div>
    </div>
  );
}
