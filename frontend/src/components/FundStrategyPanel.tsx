import { useState } from 'react';
import type { Wallet } from '../api/wallets';
import { transferUsdc } from '../api/hlRelay';
import { OwnerKeyFields } from './OwnerKeyForm';
import type { OwnerKeyController } from './useOwnerKey';
import './FundStrategyPanel.css';

// FundStrategyPanel — the one-form "fund an account" flow. Pick a recipient + amount; the transfer is a free,
// instant HL-internal usd_transfer SIGNED IN YOUR BROWSER by this wallet's owner key (the key never leaves
// the tab — see OwnerKeyForm), then RELAYED through our server to HL so every move has one audited origin. It
// moves USDC straight from this wallet's HL balance onto the recipient's. If this wallet is short on HL, top
// it up first with Deposit (which bridges from Arbitrum) — funding no longer auto-bridges.

export function FundStrategyPanel({
  token,
  wallet,
  ownerCtl,
  recipients,
  onDone,
}: {
  token: string;
  wallet: Wallet;
  ownerCtl: OwnerKeyController;
  recipients: Wallet[];
  onDone: () => void;
}) {
  const [toId, setToId] = useState<number | ''>(recipients[0]?.id ?? '');
  const [amount, setAmount] = useState('');
  const [reviewing, setReviewing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ amount: number; label: string } | null>(null);

  const amt = Number(amount);
  const recipient = recipients.find((r) => r.id === toId);
  const valid = toId !== '' && amt > 0 && !!recipient && ownerCtl.ready;

  async function submit() {
    if (!recipient) return;
    setBusy(true);
    setError(null);
    try {
      const key = await ownerCtl.ensureUnlocked();
      await transferUsdc(token, key, recipient.address, amt);
      ownerCtl.clearInputs();
      setAmount('');
      setReviewing(false);
      setDone({ amount: amt, label: recipient.label || 'the account' });
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (recipients.length === 0) {
    return (
      <div className="fund fund--empty">
        <p className="fund__hint">Add another wallet to fund it from this one.</p>
      </div>
    );
  }

  return (
    <div className="fund">
      <h3 className="fund__heading">Fund an account</h3>
      <p className="fund__hint">
        Move USDC straight from this wallet’s Hyperliquid balance onto another account’s — free and instant.
        If this wallet is short on HL, top it up first with Deposit (bridges from Arbitrum).
      </p>

      {done && (
        <div className="fund__done">
          Sent <strong>${done.amount.toFixed(2)}</strong> to {done.label} — free (HL-internal transfer).
        </div>
      )}
      {error && <div className="fund__error">{error}</div>}

      {reviewing ? (
        <div className="fund__review">
          <p>
            Fund <strong>{recipient?.label || 'the account'}</strong> with{' '}
            <strong>${amt.toFixed(2)}</strong> from <strong>{wallet.label || 'this wallet'}</strong>. This is a
            free HL-internal transfer, signed in your browser — the owner key never leaves this tab.
          </p>
          <div className="fund__actions">
            <button className="fund__confirm" onClick={submit} disabled={busy}>
              {busy ? 'Funding…' : 'Confirm & fund'}
            </button>
            <button className="fund__cancel" onClick={() => setReviewing(false)} disabled={busy}>
              Back
            </button>
          </div>
        </div>
      ) : (
        <form
          className="fund__form"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) {
              setDone(null);
              setReviewing(true);
            }
          }}
        >
          <div className="fund__row">
            <label className="fund__field">
              <span>Account to fund</span>
              <select value={toId} onChange={(e) => setToId(Number(e.target.value))}>
                {recipients.map((r) => (
                  <option key={r.id} value={r.id}>
                    {(r.label || 'wallet') + ' — ' + r.sub_account}
                  </option>
                ))}
              </select>
            </label>
            <label className="fund__field">
              <span>Amount ($ they receive)</span>
              <input
                type="number"
                min="0"
                step="1"
                placeholder="e.g. 20"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
              />
            </label>
          </div>
          <OwnerKeyFields ctl={ownerCtl} />
          <button type="submit" className="fund__review-btn" disabled={!valid}>
            Review
          </button>
        </form>
      )}
    </div>
  );
}
