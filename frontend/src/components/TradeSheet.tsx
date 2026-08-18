import { useEffect, useRef, useState } from 'react';
import { loadSession } from '../api/auth';
import { fetchLeverage } from '../api/candles';
import { closePosition, getPositions, listWallets, placeOrder, type Position, type Wallet } from '../api/wallets';
import { Sheet } from './Sheet';
import './TradeSheet.css';

// TradeSheet — the Robinhood/Phantom-style "Trade" flow launched from the Markets chart. If you DON'T already
// hold this asset: pick Long or Short, amount + leverage, review, place a market order. If you DO hold it,
// Hyperliquid nets to one side per asset, so the sheet flips to POSITION mode — it shows your position and
// only offers "Add to position" (same side) or "Close position"; the opposite side is never offered (opening
// it would just reduce/flip what you have). Reuses the order path (api/wallets.placeOrder / .closePosition →
// routes/trade.py, which reconciles the fill instantly). A mandatory Review → Confirm gates the real order.
//
// Leverage cap is PER-ASSET (HL meta.maxLeverage, GET /markets/leverage, cached); MAX_LEVERAGE is the fallback.
const MAX_LEVERAGE = 40;

function dexAndCoin(hl: string): { dex: string; coin: string } {
  const i = hl.indexOf(':');
  return i === -1 ? { dex: '', coin: hl } : { dex: hl.slice(0, i), coin: hl.slice(i + 1) };
}

function shortAddr(a: string): string {
  return a.length > 12 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a;
}

function fmtUsd(n: number): string {
  const s = n < 0 ? '−' : '';
  return `${s}$${Math.abs(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function TradeSheet({
  open,
  onClose,
  canonical,
  hl,
  price,
  onTraded,
}: {
  open: boolean;
  onClose: () => void;
  canonical: string;
  hl: string;
  price: number | null;
  onTraded?: () => void; // fired after a fill so the page can refresh position/history instantly
}) {
  const session = loadSession();
  const token = session?.token ?? '';
  const offline = session?.offline ?? false;

  const [wallets, setWallets] = useState<Wallet[]>([]);
  const [walletId, setWalletId] = useState<number | null>(null);
  const [side, setSide] = useState<'long' | 'short'>('long');
  const [amount, setAmount] = useState('');
  const [lev, setLev] = useState(3);
  const [levMap, setLevMap] = useState<Record<string, number>>({});
  const [pos, setPos] = useState<Position | null>(null); // existing position in THIS asset on the selected wallet
  const [walletsLoading, setWalletsLoading] = useState(true); // gates rendering until we know which wallet to use
  const [posLoading, setPosLoading] = useState(true); // gates rendering until we know pos/no-pos, so the
  // no-position Long/Short screen never flashes before a real position finishes loading
  const [mode, setMode] = useState<'add' | 'close'>('close'); // when holding a position
  const [reviewKind, setReviewKind] = useState<'order' | 'close'>('order');
  const [reviewing, setReviewing] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const { dex, coin } = dexAndCoin(hl);

  // Load the account's wallets when the sheet opens (only trade-enabled ones can place orders).
  useEffect(() => {
    if (!open || !token || offline) return;
    let stop = false;
    listWallets(token)
      .then((ws) => {
        if (stop) return;
        setWallets(ws);
        setWalletId((prev) => {
          if (prev && ws.some((w) => w.id === prev && w.trade_enabled)) return prev;
          return ws.find((w) => w.trade_enabled)?.id ?? null;
        });
      })
      .catch((e) => !stop && setError(e instanceof Error ? e.message : String(e)))
      .finally(() => !stop && setWalletsLoading(false));
    return () => {
      stop = true;
    };
  }, [open, token, offline]);

  // Reset the transient bits each time the sheet opens.
  useEffect(() => {
    if (open) {
      setReviewing(false);
      setDone(null);
      setError(null);
      setMode('close');
      setWalletsLoading(true);
      setPosLoading(true);
    }
  }, [open]);

  // Per-asset leverage caps (HL meta via our backend); falls back to MAX_LEVERAGE if unavailable.
  useEffect(() => {
    if (!open) return;
    let stop = false;
    fetchLeverage()
      .then((r) => !stop && setLevMap(r.leverage))
      .catch(() => {});
    return () => {
      stop = true;
    };
  }, [open]);

  const tradeWallets = wallets.filter((w) => w.trade_enabled);
  const wallet = tradeWallets.find((w) => w.id === walletId) ?? null;

  // Detect an existing position in THIS asset on the selected wallet (HL nets to one side per asset).
  useEffect(() => {
    if (!open || !wallet || offline) {
      setPos(null);
      return;
    }
    let stop = false;
    getPositions(token, wallet.id).then(
      (r) => {
        if (stop) return;
        const wireDex = (p: Position) => (p.dex === 'main' ? '' : p.dex);
        setPos(r.positions.find((p) => wireDex(p) === dex && p.symbol.toUpperCase() === coin.toUpperCase()) ?? null);
        setPosLoading(false);
      },
      () => {
        if (stop) return;
        setPos(null);
        setPosLoading(false);
      },
    );
    return () => {
      stop = true;
    };
  }, [open, wallet?.id, hl, token, offline, done]); // re-check after a fill (done changes)

  const notional = Number(amount);
  const maxLev = Math.max(1, Math.round(levMap[hl] ?? MAX_LEVERAGE));
  const valid = wallet !== null && notional >= 10 && lev >= 1 && lev <= maxLev;
  const addValid = wallet !== null && notional >= 10;

  // Keep the chosen leverage within the asset's cap (e.g. after switching to a lower-max asset).
  useEffect(() => {
    setLev((l) => Math.min(l, maxLev));
  }, [maxLev]);

  // Place an order — a fresh position (side/leverage from the form) OR an add to an existing one (same side,
  // the position's own leverage).
  // Ref (not state) so a double-click can never fire two orders: state updates only apply on the next
  // render, but a ref flips synchronously inside the first click's handler.
  const placingRef = useRef(false);

  async function confirm() {
    if (!wallet || placingRef.current) return;
    placingRef.current = true;
    setPlacing(true);
    setError(null);
    try {
      const orderSide = pos ? (pos.side === 'long' ? 'buy' : 'sell') : side === 'long' ? 'buy' : 'sell';
      const orderLev = pos ? Math.max(1, Math.round(pos.leverage ?? lev)) : lev;
      const res = await placeOrder(token, wallet.id, {
        dex,
        coin,
        side: orderSide,
        notional_usd: notional,
        leverage: orderLev,
        isolated: true,
      });
      setDone(
        pos
          ? `Added ${res.qty} ${canonical} to your ${pos.side} @ ${res.avg_px}.`
          : `${side === 'long' ? 'Long' : 'Short'} ${res.qty} ${canonical} filled @ ${res.avg_px}.`,
      );
      setReviewing(false);
      setAmount('');
      onTraded?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      placingRef.current = false;
      setPlacing(false);
    }
  }

  // Fully close the current position (reduce-only market order).
  async function confirmClose() {
    if (!wallet || !pos || placingRef.current) return;
    placingRef.current = true;
    setPlacing(true);
    setError(null);
    try {
      const res = await closePosition(token, wallet.id, { dex, coin });
      setDone(`Closed your ${pos.side} — ${res.qty} ${canonical} @ ${res.avg_px}.`);
      setReviewing(false);
      onTraded?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      placingRef.current = false;
      setPlacing(false);
    }
  }

  const subtitle = (
    <span className="mono">
      {price != null ? `$${price.toLocaleString(undefined, { maximumFractionDigits: price < 10 ? 4 : 2 })}` : ''}
      {dex ? ` · ${dex} perp` : ' · perp'}
    </span>
  );

  const walletPicker = tradeWallets.length > 1 && (
    <label className="ts__field">
      <span className="ts__label">Wallet</span>
      <select className="ts__select" value={walletId ?? ''} onChange={(e) => setWalletId(Number(e.target.value))}>
        {tradeWallets.map((w) => (
          <option key={w.id} value={w.id}>
            {(w.label || 'Unnamed') + ' — ' + shortAddr(w.address)}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <Sheet open={open} onClose={onClose} title={`Trade ${canonical}`} subtitle={subtitle}>
      {!session || offline ? (
        <p className="ts__msg">Sign in to trade — then come back here.</p>
      ) : walletsLoading ? (
        <p className="ts__msg">Loading…</p>
      ) : tradeWallets.length === 0 ? (
        <p className="ts__msg">
          No trade-enabled wallet yet. On the <strong>Home → Perps</strong> tile choose{' '}
          <strong>Enable trading</strong> first.
        </p>
      ) : done ? (
        <div className="ts__done">
          <div className="ts__done-mark">✓</div>
          <p>{done}</p>
          <button className="ts__primary" onClick={onClose}>Done</button>
        </div>
      ) : reviewing ? (
        <div className="ts__review">
          {reviewKind === 'close' && pos ? (
            <p>
              Close your{' '}
              <strong className={pos.side === 'long' ? 'ts__long' : 'ts__short'}>{pos.side}</strong> of{' '}
              <strong>{pos.size} {canonical}</strong> at market (≤2% slippage), from{' '}
              <strong>{wallet?.label || 'wallet'}</strong>.
            </p>
          ) : (
            <p>
              {pos ? (
                <>
                  Add <strong>${notional.toFixed(2)}</strong> to your{' '}
                  <strong className={pos.side === 'long' ? 'ts__long' : 'ts__short'}>{pos.side}</strong> of{' '}
                  <strong>{canonical}</strong>
                </>
              ) : (
                <>
                  <strong className={side === 'long' ? 'ts__long' : 'ts__short'}>
                    {side === 'long' ? 'Long' : 'Short'}
                  </strong>{' '}
                  ${notional.toFixed(2)} of <strong>{canonical}</strong> at <strong>{lev}×</strong>
                </>
              )}{' '}
              isolated, market price (≤2% slippage), from <strong>{wallet?.label || 'wallet'}</strong>.
            </p>
          )}
          {error && <div className="ts__error">{error}</div>}
          <button className="ts__primary" onClick={reviewKind === 'close' ? confirmClose : confirm} disabled={placing}>
            {placing ? (reviewKind === 'close' ? 'Closing…' : 'Placing…') : reviewKind === 'close' ? 'Confirm close' : 'Confirm order'}
          </button>
          <button className="ts__ghost" onClick={() => setReviewing(false)} disabled={placing}>
            Back
          </button>
        </div>
      ) : posLoading ? (
        <p className="ts__msg">Loading…</p>
      ) : pos ? (
        // ---- POSITION mode: you already hold this asset ----
        <div className="ts__form">
          <div className="ts__pos">
            <div className="ts__pos-row">
              <span className={`ts__pos-side ts__${pos.side}`}>{pos.side.toUpperCase()}</span>
              <span className="ts__pos-size mono">{pos.size} {canonical}</span>
            </div>
            <div className="ts__pos-meta">
              <span>Entry <b className="mono">${pos.entry_px}</b></span>
              {pos.leverage != null && <span>{pos.leverage}× {pos.isolated ? 'isolated' : 'cross'}</span>}
              <span className={pos.unrealized_pnl >= 0 ? 'ts__long' : 'ts__short'}>
                uPnL <b className="mono">{fmtUsd(pos.unrealized_pnl)}</b>
              </span>
            </div>
          </div>

          <div className="ts__choice">
            <button className={`ts__ls ts__ls--plain${mode === 'close' ? ' is-on' : ''}`} onClick={() => setMode('close')}>
              <span className="ts__ls-k">Close</span>
              <span className="ts__ls-s">exit the position</span>
            </button>
            <button className={`ts__ls ts__ls--plain${mode === 'add' ? ' is-on' : ''}`} onClick={() => setMode('add')}>
              <span className="ts__ls-k">Add</span>
              <span className="ts__ls-s">increase your {pos.side}</span>
            </button>
          </div>

          {walletPicker}

          {mode === 'add' ? (
            <>
              <label className="ts__field">
                <span className="ts__label">Amount ($) to add</span>
                <input
                  className="ts__input"
                  type="number"
                  min="10"
                  step="1"
                  placeholder="20"
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                />
              </label>
              {error && <div className="ts__error">{error}</div>}
              <button
                className="ts__primary"
                disabled={!addValid}
                onClick={() => {
                  setReviewKind('order');
                  setReviewing(true);
                }}
              >
                Review add
              </button>
            </>
          ) : (
            <>
              {error && <div className="ts__error">{error}</div>}
              <button
                className="ts__primary"
                onClick={() => {
                  setReviewKind('close');
                  setReviewing(true);
                }}
              >
                Close position
              </button>
            </>
          )}
        </div>
      ) : (
        // ---- OPEN mode: no position yet ----
        <div className="ts__form">
          <div className="ts__choice">
            <button
              className={`ts__ls ts__ls--long${side === 'long' ? ' is-on' : ''}`}
              onClick={() => setSide('long')}
            >
              <span className="ts__ls-k">Long</span>
              <span className="ts__ls-s">price goes up</span>
            </button>
            <button
              className={`ts__ls ts__ls--short${side === 'short' ? ' is-on' : ''}`}
              onClick={() => setSide('short')}
            >
              <span className="ts__ls-k">Short</span>
              <span className="ts__ls-s">price goes down</span>
            </button>
          </div>

          {walletPicker}

          <label className="ts__field">
            <span className="ts__label">Amount ($)</span>
            <input
              className="ts__input"
              type="number"
              min="10"
              step="1"
              placeholder="20"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>

          <div className="ts__field">
            <span className="ts__label">
              Leverage <strong className="ts__lev-val">{lev}×</strong>
              <span className="ts__lev-max"> · max {maxLev}×</span>
            </span>
            <div className="ts__lev">
              <input
                className="ts__slider"
                type="range"
                min={1}
                max={maxLev}
                value={lev}
                onChange={(e) => setLev(Number(e.target.value))}
                aria-label="Leverage"
              />
              <input
                className="ts__lev-num"
                type="number"
                min={1}
                max={maxLev}
                value={lev}
                onChange={(e) => setLev(Math.max(1, Math.min(maxLev, Number(e.target.value) || 1)))}
              />
            </div>
          </div>

          {error && <div className="ts__error">{error}</div>}
          <button
            className="ts__primary"
            disabled={!valid}
            onClick={() => {
              setReviewKind('order');
              setReviewing(true);
            }}
          >
            Review {side === 'long' ? 'long' : 'short'}
          </button>
        </div>
      )}
    </Sheet>
  );
}
