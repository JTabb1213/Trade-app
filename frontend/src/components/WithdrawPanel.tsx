import { useState } from 'react';
import type { Wallet } from '../api/wallets';
import { withdrawUsdc } from '../api/hlRelay';
import { OwnerKeyFields } from './OwnerKeyForm';
import type { OwnerKeyController } from './useOwnerKey';
import './WithdrawPanel.css';

// WithdrawPanel — move USDC OFF Hyperliquid back to an Arbitrum address (withdraw3). SIGNED entirely in your
// browser by this wallet's owner key (the key never leaves the tab — see OwnerKeyForm), then RELAYED through
// our server to HL so every move has one audited origin. Hyperliquid charges a flat $1 fee, so the
// destination receives your amount minus $1. Defaults the destination to this wallet's own Arbitrum address
// (same keypair) — the common "cash out to my own on-chain wallet" case — but you can send anywhere.

const ADDR_RE = /^0x[0-9a-fA-F]{40}$/;
const HL_FEE = 1;

export function WithdrawPanel({
  token,
  wallet,
  ownerCtl,
  onDone,
}: {
  token: string;
  wallet: Wallet;
  ownerCtl: OwnerKeyController;
  onDone: () => void;
}) {
  const [destination, setDestination] = useState(wallet.address);
  const [amount, setAmount] = useState('');
  const [reviewing, setReviewing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ amount: number; to: string } | null>(null);

  const amt = Number(amount);
  const destValid = ADDR_RE.test(destination.trim());
  // Must clear the $1 HL fee to leave anything for the destination.
  const valid = destValid && amt > HL_FEE && ownerCtl.ready;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const key = await ownerCtl.ensureUnlocked();
      await withdrawUsdc(token, key, destination.trim(), amt, wallet.id);
      ownerCtl.clearInputs();
      setAmount('');
      setReviewing(false);
      setDone({ amount: amt, to: destination.trim() });
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="withdraw">
      <h3 className="withdraw__heading">Withdraw to Arbitrum</h3>
      <p className="withdraw__hint">
        Send USDC from this wallet’s Hyperliquid balance to any Arbitrum address. Hyperliquid charges a flat
        ${HL_FEE.toFixed(2)} fee — the destination receives your amount minus ${HL_FEE.toFixed(2)}.
      </p>

      {done && (
        <div className="withdraw__done">
          Withdrew <strong>${done.amount.toFixed(2)}</strong> to{' '}
          <span className="withdraw__addr">{done.to}</span> — arriving on Arbitrum shortly (minus the $
          {HL_FEE.toFixed(2)} fee).
        </div>
      )}
      {error && <div className="withdraw__error">{error}</div>}

      {reviewing ? (
        <div className="withdraw__review">
          <p>
            Withdraw <strong>${amt.toFixed(2)}</strong> from <strong>{wallet.label || 'this wallet'}</strong>{' '}
            to <span className="withdraw__addr">{destination.trim()}</span>. After Hyperliquid’s $
            {HL_FEE.toFixed(2)} fee the destination receives{' '}
            <strong>${(amt - HL_FEE).toFixed(2)}</strong>. Signed in your browser — the owner key never leaves
            this tab.
          </p>
          <div className="withdraw__actions">
            <button className="withdraw__confirm" onClick={submit} disabled={busy}>
              {busy ? 'Withdrawing…' : 'Confirm & withdraw'}
            </button>
            <button className="withdraw__cancel" onClick={() => setReviewing(false)} disabled={busy}>
              Back
            </button>
          </div>
        </div>
      ) : (
        <form
          className="withdraw__form"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) {
              setDone(null);
              setReviewing(true);
            }
          }}
        >
          <label className="withdraw__field">
            <span>Destination (Arbitrum address)</span>
            <input
              className="withdraw__addr-input"
              type="text"
              placeholder="0x…"
              value={destination}
              onChange={(e) => setDestination(e.target.value)}
              spellCheck={false}
              autoComplete="off"
            />
          </label>
          {destination.trim() && !destValid && (
            <div className="withdraw__note">Enter a valid 0x… Arbitrum address (40 hex characters).</div>
          )}
          <label className="withdraw__field">
            <span>Amount ($ from HL, incl. fee)</span>
            <input
              type="number"
              min="0"
              step="1"
              placeholder="e.g. 20"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          {amount.trim() && amt <= HL_FEE && (
            <div className="withdraw__note">Must be more than the ${HL_FEE.toFixed(2)} fee.</div>
          )}
          <OwnerKeyFields ctl={ownerCtl} />
          <button type="submit" className="withdraw__review-btn" disabled={!valid}>
            Review
          </button>
        </form>
      )}
    </div>
  );
}
