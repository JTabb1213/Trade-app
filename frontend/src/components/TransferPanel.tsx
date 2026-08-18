import { useState } from 'react';
import type { Wallet } from '../api/wallets';
import { transferUsdc } from '../api/hlRelay';
import { OwnerKeyFields } from './OwnerKeyForm';
import type { OwnerKeyController } from './useOwnerKey';
import './TransferPanel.css';

// TransferPanel — Fund/Defund one wallet to another of your own (hub-and-spoke: treasury <-> strategy book).
// A free, instant HL-internal usd_transfer SIGNED IN YOUR BROWSER by this wallet's owner key (the key never
// leaves the tab — see OwnerKeyForm), then RELAYED through our server to HL so every move has one audited
// origin. "Defund" is just opening the strategy wallet's panel and sending back to the treasury, signed by
// that wallet's own key. No bridge, no ETH, no fee (HL's $1 fee is on withdrawals). A Review -> Confirm gates it.

export function TransferPanel({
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
  const [done, setDone] = useState<string | null>(null);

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
      setDone(`Sent $${amt.toFixed(2)} to ${recipient.label ?? 'wallet'}.`);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (recipients.length === 0) {
    return (
      <div className="transfer transfer--empty">
        <p className="transfer__hint">Add another wallet to move funds to or from this one.</p>
      </div>
    );
  }

  return (
    <div className="transfer">
      <h3 className="transfer__heading">Move funds (Fund / Defund)</h3>
      {done && <div className="transfer__done">{done}</div>}
      {error && <div className="transfer__error">{error}</div>}

      {reviewing ? (
        <div className="transfer__review">
          <p>
            Send <strong>${amt.toFixed(2)}</strong> USDC from <strong>{wallet.label || 'this wallet'}</strong> →{' '}
            <strong>{recipient?.label || 'wallet'}</strong>. No fee — internal HL transfers are free. Signed in
            your browser — the owner key never leaves this tab.
          </p>
          <div className="transfer__actions">
            <button className="transfer__confirm" onClick={submit} disabled={busy}>
              {busy ? 'Sending…' : 'Confirm & send'}
            </button>
            <button className="transfer__cancel" onClick={() => setReviewing(false)} disabled={busy}>
              Back
            </button>
          </div>
        </div>
      ) : (
        <form
          className="transfer__form"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) {
              setDone(null);
              setReviewing(true);
            }
          }}
        >
          <div className="transfer__row">
            <label className="transfer__field">
              <span>To</span>
              <select value={toId} onChange={(e) => setToId(Number(e.target.value))}>
                {recipients.map((r) => (
                  <option key={r.id} value={r.id}>
                    {(r.label || 'wallet') + ' — ' + r.sub_account}
                  </option>
                ))}
              </select>
            </label>
            <label className="transfer__field">
              <span>Amount ($)</span>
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
          <button type="submit" className="transfer__review-btn" disabled={!valid}>
            Review transfer
          </button>
        </form>
      )}
    </div>
  );
}
