import { useEffect, useState } from 'react';
import { loadSession } from '../api/auth';
import { ApiError } from '../api/client';
import { getTradingLimits, setMaxOrderUsd } from '../api/settings';
import { AuthGate } from './AuthGate';
import './TradingLimits.css';

// TradingLimits — Account menu > Trading limits. The customizable per-order safety cap on manual
// trading: an order over this size is rejected server-side before it reaches Hyperliquid. Applies
// ONLY to perpetual futures orders (crypto perps + the stock-perp builder dex) — this app has no
// spot-trading action, so there's nothing else for it to gate. One number per account, shared across
// every book/wallet — not per-wallet (see backend's services/accounts/settings.py).

export function TradingLimits() {
  const [session, setSession] = useState(() => loadSession());
  if (!session) {
    return (
      <div className="tlimits">
        <AuthGate onAuthenticated={setSession} />
      </div>
    );
  }
  if (session.offline) {
    return <div className="tlimits__status">Offline — sign in online to change trading limits.</div>;
  }
  return <TradingLimitsInner token={session.token} />;
}

function TradingLimitsInner({ token }: { token: string }) {
  const [current, setCurrent] = useState<number | null>(null);
  const [value, setValue] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let stop = false;
    getTradingLimits(token).then(
      (t) => {
        if (stop) return;
        setCurrent(t.max_order_usd);
        setValue(String(t.max_order_usd));
        setLoading(false);
      },
      (e: unknown) => {
        if (stop) return;
        setError(e instanceof Error ? e.message : String(e));
        setLoading(false);
      },
    );
    return () => {
      stop = true;
    };
  }, [token]);

  const parsed = Number(value);
  const dirty = current !== null && value.trim() !== '' && parsed !== current;
  // Mirrors the backend's bounds (services/accounts/settings.py: MIN_NOTIONAL_USD / MAX_ORDER_USD_CEILING) —
  // just for instant feedback; the server re-validates regardless.
  const valid = value.trim() !== '' && Number.isFinite(parsed) && parsed >= 10 && parsed <= 100000;

  async function save() {
    if (!valid) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      const t = await setMaxOrderUsd(token, parsed);
      setCurrent(t.max_order_usd);
      setValue(String(t.max_order_usd));
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <div className="tlimits__status">Loading…</div>;

  return (
    <div className="tlimits">
      <p className="tlimits__blurb">
        The most a single order can be, in USD. This applies only to <strong>perpetual futures</strong> orders
        placed through this app — crypto perps and stock perps — since that's the only kind of trade it can
        place. It doesn't limit deposits, withdrawals, or how much you can hold.
      </p>

      {error && <div className="tlimits__error">{error}</div>}

      <label className="tlimits__field">
        <span>Max order size (USD)</span>
        <div className="tlimits__input-wrap">
          <span className="tlimits__prefix">$</span>
          <input
            type="number"
            inputMode="decimal"
            min={10}
            max={100000}
            step="1"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </div>
        <span className="tlimits__hint">Between $10 (Hyperliquid's own order minimum) and $100,000.</span>
      </label>

      <button className="tlimits__save" disabled={!valid || !dirty || saving} onClick={save}>
        {saving ? 'Saving…' : saved ? 'Saved ✓' : 'Save'}
      </button>
    </div>
  );
}
