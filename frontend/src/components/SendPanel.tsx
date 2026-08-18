import { useState } from 'react';
import type { Wallet } from '../api/wallets';
import { prepareSend, submitSend, type SendResult } from '../api/send';
import { signSendAuthorizations, validateRecipient, type SendPlan } from '../keystore/send';
import { OwnerKeyFields } from './OwnerKeyForm';
import type { OwnerKeyController } from './useOwnerKey';
import './WithdrawPanel.css';

// SendPanel — gaslessly send USDC from THIS wallet's Arbitrum CASH RESERVE to any Arbitrum address, using
// USDC's own EIP-3009 transferWithAuthorization. The owner key signs two free, off-chain authorizations in
// the browser (keystore/send.ts — recipient + a small fee; never leaves the tab); the server-side relayer
// submits them and pays the gas, so this wallet never needs ETH. Unlike Withdraw (which moves money OFF
// Hyperliquid and pays HL's $1 fee), this moves the on-chain cash you already hold on Arbitrum — no HL
// round-trip. The recipient field REQUIRES a checksummed address so a typo can't slip through unchecked. A
// Review -> Confirm step gates the real send.

function txHref(hash: string): string {
  return 'https://arbiscan.io/tx/' + (hash.startsWith('0x') ? hash : '0x' + hash);
}

export function SendPanel({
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
  const [to, setTo] = useState('');
  const [amount, setAmount] = useState('');
  const [plan, setPlan] = useState<SendPlan | null>(null);
  const [busy, setBusy] = useState<null | 'preparing' | 'submitting'>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<SendResult | null>(null);

  const amt = Number(amount);
  const recip = validateRecipient(to);
  const showAddrError = to.trim().length > 0 && !recip.ok;
  const valid = recip.ok && amt > 0 && ownerCtl.ready;

  // Step 1 — keyless: server checks the recipient + on-chain balance and returns the authorization context.
  async function review() {
    if (!recip.ok) return;
    setBusy('preparing');
    setError(null);
    try {
      setDone(null);
      setPlan(await prepareSend(token, wallet.id, recip.address, amt));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  // Step 2 — sign both EIP-3009 authorizations in the browser, then relay them for the server to submit.
  async function confirm() {
    if (!plan || !recip.ok) return;
    setBusy('submitting');
    setError(null);
    try {
      const key = await ownerCtl.ensureUnlocked();
      const submission = await signSendAuthorizations(key, plan, recip.address, amt);
      const res = await submitSend(token, wallet.id, amt, submission);
      ownerCtl.clearInputs();
      setAmount('');
      setTo('');
      setPlan(null);
      setDone(res);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="withdraw">
      <h3 className="withdraw__heading">Send cash (Arbitrum USDC)</h3>
      <p className="withdraw__hint">
        Send USDC from this wallet’s Arbitrum cash reserve to any Arbitrum address. Gasless — the relayer pays
        the gas, so this wallet never needs ETH. Signed in your browser; the owner key never leaves this tab.
      </p>

      {done && (
        <div className="withdraw__done">
          Sent <strong>${done.sent_usd.toFixed(2)}</strong> to{' '}
          <span className="withdraw__addr">{done.to}</span>
          {done.fee_usd > 0 && <> (${done.fee_usd.toFixed(2)} fee)</>}.{' '}
          <a href={txHref(done.tx)} target="_blank" rel="noreferrer">
            view tx ↗
          </a>
        </div>
      )}
      {error && <div className="withdraw__error">{error}</div>}

      {plan ? (
        <div className="withdraw__review">
          <p>
            Send from <strong>{wallet.label || 'this wallet'}</strong>’s Arbitrum cash →{' '}
            <span className="withdraw__addr">{plan.to}</span>. After the{' '}
            <strong>${plan.fee_usd.toFixed(2)}</strong> fee the recipient receives{' '}
            <strong>${plan.sent_usd.toFixed(2)}</strong> (${plan.amount_usd.toFixed(2)} total). Gasless — the
            relayer covers the gas. Signed in your browser — the owner key never leaves this tab.
          </p>
          <div className="withdraw__actions">
            <button className="withdraw__confirm" onClick={confirm} disabled={busy !== null}>
              {busy === 'submitting' ? 'Sending…' : 'Confirm & send'}
            </button>
            <button className="withdraw__cancel" onClick={() => setPlan(null)} disabled={busy !== null}>
              Back
            </button>
          </div>
        </div>
      ) : (
        <form
          className="withdraw__form"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && busy === null) void review();
          }}
        >
          <label className="withdraw__field">
            <span>Recipient (Arbitrum address)</span>
            <input
              className="withdraw__addr-input"
              type="text"
              placeholder="0x…"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              spellCheck={false}
              autoComplete="off"
            />
          </label>
          {showAddrError && <div className="withdraw__note">{recip.error}</div>}
          <label className="withdraw__field">
            <span>Amount ($ USDC, fee included)</span>
            <input
              type="number"
              min="0"
              step="0.01"
              placeholder="e.g. 5"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          <OwnerKeyFields ctl={ownerCtl} />
          <button type="submit" className="withdraw__review-btn" disabled={!valid || busy !== null}>
            {busy === 'preparing' ? 'Checking…' : 'Review send'}
          </button>
        </form>
      )}
    </div>
  );
}
