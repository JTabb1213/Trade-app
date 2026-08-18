import { useCallback, useEffect, useState } from 'react';
import {
  closePosition,
  getPositions,
  placeOrder,
  type Position,
  type Wallet,
} from '../api/wallets';
import { formatUSD } from '../format';
import './TradePanel.css';

// TradePanel — live positions + manual enter/exit for one wallet, using its stored agent key. Reading
// positions never needs a key (works even before trading is enabled); placing/closing an order does,
// so those controls are disabled until the wallet shows trade_enabled (see TradeToggle above this).
// Every order goes through an explicit "Review -> Confirm" step before it's actually submitted — this
// places real money on a real exchange, so no single click should fire an order.

const DEX_OPTIONS: { value: string; label: string }[] = [
  { value: '', label: 'Crypto (main)' },
  { value: 'xyz', label: 'Stocks (xyz)' },
];

function fmtQty(n: number): string {
  return n.toLocaleString(undefined, { maximumFractionDigits: 6 });
}

function PositionRow({
  p,
  busy,
  onClose,
}: {
  p: Position;
  busy: boolean;
  onClose: (p: Position) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <div className="tradepanel__posrow">
      <div className="tradepanel__posrow-main">
        <span className={`tradepanel__side tradepanel__side--${p.side}`}>{p.side.toUpperCase()}</span>
        <span className="tradepanel__symbol">{p.symbol}</span>
        <span className="tradepanel__dex">{p.dex}</span>
      </div>
      <div className="tradepanel__posrow-stats">
        <span>size {fmtQty(p.size)}</span>
        <span>entry {formatUSD(p.entry_px)}</span>
        <span className={p.unrealized_pnl >= 0 ? 'tradepanel__pnl--good' : 'tradepanel__pnl--bad'}>
          uPnL {formatUSD(p.unrealized_pnl)}
        </span>
        {p.leverage && <span>{p.leverage}x {p.isolated ? 'isolated' : 'cross'}</span>}
        {p.liquidation_px && <span>liq {formatUSD(p.liquidation_px)}</span>}
      </div>
      {confirming ? (
        <div className="tradepanel__confirm">
          <span>Close this position?</span>
          <button
            className="tradepanel__confirm-yes"
            disabled={busy}
            onClick={() => {
              onClose(p);
              setConfirming(false);
            }}
          >
            {busy ? '…' : 'Confirm close'}
          </button>
          <button className="tradepanel__confirm-no" onClick={() => setConfirming(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <button className="tradepanel__close-btn" onClick={() => setConfirming(true)} disabled={busy}>
          Close
        </button>
      )}
    </div>
  );
}

type Draft = {
  dex: string;
  coin: string;
  side: 'buy' | 'sell';
  notionalUsd: string;
  leverage: string;
  isolated: boolean;
};

const EMPTY_DRAFT: Draft = { dex: '', coin: '', side: 'buy', notionalUsd: '', leverage: '2', isolated: true };

export function TradePanel({ token, wallet }: { token: string; wallet: Wallet }) {
  const [positions, setPositions] = useState<Position[] | null>(null);
  const [withdrawable, setWithdrawable] = useState<number | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [closingSymbol, setClosingSymbol] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [reviewing, setReviewing] = useState(false);
  const [placing, setPlacing] = useState(false);

  const refresh = useCallback(() => {
    setLoadError(null);
    getPositions(token, wallet.id)
      .then((r) => {
        setPositions(r.positions);
        setWithdrawable(r.withdrawable);
      })
      .catch((e) => setLoadError(e instanceof Error ? e.message : String(e)));
  }, [token, wallet.id]);

  useEffect(() => refresh(), [refresh]);

  async function handleClose(p: Position) {
    setActionError(null);
    setClosingSymbol(p.symbol);
    try {
      await closePosition(token, wallet.id, { dex: p.dex === 'main' ? '' : p.dex, coin: p.symbol });
      refresh();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setClosingSymbol(null);
    }
  }

  const notional = Number(draft.notionalUsd);
  const leverage = Number(draft.leverage);
  const draftValid =
    draft.coin.trim().length > 0 && notional > 0 && Number.isFinite(leverage) && leverage >= 1;

  async function handleConfirmOrder() {
    setPlacing(true);
    setActionError(null);
    try {
      await placeOrder(token, wallet.id, {
        dex: draft.dex,
        coin: draft.coin.trim().toUpperCase(),
        side: draft.side,
        notional_usd: notional,
        leverage,
        isolated: draft.isolated,
      });
      setDraft(EMPTY_DRAFT);
      setReviewing(false);
      refresh();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setPlacing(false);
    }
  }

  if (!wallet.trade_enabled) {
    return (
      <div className="tradepanel tradepanel--disabled">
        <p className="tradepanel__hint">Enable trading above to place or close orders on this wallet.</p>
      </div>
    );
  }

  return (
    <div className="tradepanel">
      <div className="tradepanel__header">
        <h3 className="tradepanel__heading">Positions</h3>
        {withdrawable !== null && (
          <span className="tradepanel__withdrawable">{formatUSD(withdrawable)} available</span>
        )}
      </div>

      {loadError && <div className="tradepanel__error">Couldn’t load positions: {loadError}</div>}
      {actionError && <div className="tradepanel__error">{actionError}</div>}

      {positions === null && !loadError ? (
        <p className="tradepanel__hint">Loading…</p>
      ) : positions && positions.length === 0 ? (
        <p className="tradepanel__hint">No open positions.</p>
      ) : (
        <div className="tradepanel__positions">
          {positions?.map((p) => (
            <PositionRow
              key={`${p.dex}:${p.symbol}`}
              p={p}
              busy={closingSymbol === p.symbol}
              onClose={handleClose}
            />
          ))}
        </div>
      )}

      <h3 className="tradepanel__heading tradepanel__heading--spaced">New order</h3>

      {reviewing ? (
        <div className="tradepanel__review">
          <p>
            <strong>{draft.side === 'buy' ? 'BUY' : 'SELL'}</strong> ${notional.toFixed(2)} notional of{' '}
            <strong>{draft.coin.trim().toUpperCase()}</strong> on{' '}
            {draft.dex === 'xyz' ? 'the stock (xyz) dex' : 'the crypto (main) dex'} at{' '}
            <strong>{leverage}x</strong> {draft.isolated ? 'isolated' : 'cross'} margin, market price
            (≤2% slippage).
          </p>
          <div className="tradepanel__review-actions">
            <button className="tradepanel__confirm-yes" onClick={handleConfirmOrder} disabled={placing}>
              {placing ? 'Placing…' : 'Confirm & place order'}
            </button>
            <button className="tradepanel__confirm-no" onClick={() => setReviewing(false)} disabled={placing}>
              Back
            </button>
          </div>
        </div>
      ) : (
        <form
          className="tradepanel__form"
          onSubmit={(e) => {
            e.preventDefault();
            if (draftValid) setReviewing(true);
          }}
        >
          <div className="tradepanel__form-row">
            <label className="tradepanel__field">
              <span>Venue</span>
              <select
                value={draft.dex}
                onChange={(e) => setDraft((d) => ({ ...d, dex: e.target.value }))}
              >
                {DEX_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="tradepanel__field">
              <span>Symbol</span>
              <input
                type="text"
                placeholder="e.g. SOL"
                value={draft.coin}
                onChange={(e) => setDraft((d) => ({ ...d, coin: e.target.value }))}
                spellCheck={false}
                autoComplete="off"
              />
            </label>
            <label className="tradepanel__field">
              <span>Side</span>
              <select
                value={draft.side}
                onChange={(e) => setDraft((d) => ({ ...d, side: e.target.value as 'buy' | 'sell' }))}
              >
                <option value="buy">Buy / Long</option>
                <option value="sell">Sell / Short</option>
              </select>
            </label>
          </div>
          <div className="tradepanel__form-row">
            <label className="tradepanel__field">
              <span>Notional ($)</span>
              <input
                type="number"
                min="10"
                step="1"
                placeholder="20"
                value={draft.notionalUsd}
                onChange={(e) => setDraft((d) => ({ ...d, notionalUsd: e.target.value }))}
              />
            </label>
            <label className="tradepanel__field">
              <span>Leverage</span>
              <input
                type="number"
                min="1"
                max="50"
                value={draft.leverage}
                onChange={(e) => setDraft((d) => ({ ...d, leverage: e.target.value }))}
              />
            </label>
            <label className="tradepanel__checkbox">
              <input
                type="checkbox"
                checked={draft.isolated}
                onChange={(e) => setDraft((d) => ({ ...d, isolated: e.target.checked }))}
              />
              <span>Isolated margin</span>
            </label>
          </div>
          <button type="submit" className="tradepanel__review-btn" disabled={!draftValid}>
            Review order
          </button>
        </form>
      )}
    </div>
  );
}
