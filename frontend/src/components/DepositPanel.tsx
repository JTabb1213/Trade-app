import { useState } from 'react';
import { prepareDeposit, submitDeposit, type DepositResult } from '../api/deposit';
import { signDepositPermits, type DepositPlan } from '../keystore/deposit';
import type { Wallet } from '../api/wallets';
import { OwnerKeyFields } from './OwnerKeyForm';
import type { OwnerKeyController } from './useOwnerKey';
import './DepositPanel.css';

// DepositPanel — on-ramp Arbitrum USDC ONTO this wallet's own Hyperliquid account (the "get money onto HL"
// step, before Fund distributes it between books). Gasless and now browser-signed: /deposit/prepare reads
// the chain state, the browser signs the EIP-2612 permits locally (keystore/deposit.ts — owner key never
// leaves the tab), and /deposit/submit relays them; the server-side relayer pays the gas and skims a flat
// ~$1 fee, so this wallet never needs ETH. The first deposit folds in a one-time setup signature. A
// mandatory Review -> Confirm step gates the real bridge. Distinct from TransferPanel (HL-internal transfer).

const MIN_TOTAL = 6; // must leave >= $5 after the ~$1 fee (Hyperliquid's Bridge2 minimum)
const ARBISCAN = 'https://arbiscan.io/tx/';

function txHref(hash: string): string {
  return ARBISCAN + (hash.startsWith('0x') ? hash : '0x' + hash);
}

export function DepositPanel({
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
  const [amount, setAmount] = useState('');
  const [plan, setPlan] = useState<DepositPlan | null>(null);
  const [busy, setBusy] = useState<null | 'preparing' | 'submitting'>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<DepositResult | null>(null);

  const amt = Number(amount);
  const valid = amt >= MIN_TOTAL && ownerCtl.ready;

  // Step 1 — keyless: ask the server for the fee split + permit context, then show the review.
  async function review() {
    setBusy('preparing');
    setError(null);
    try {
      setDone(null);
      setPlan(await prepareDeposit(token, wallet.id, amt));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  // Step 2 — sign the permits in the browser, then relay the signatures for the server to submit.
  async function confirm() {
    if (!plan) return;
    setBusy('submitting');
    setError(null);
    try {
      const key = await ownerCtl.ensureUnlocked();
      const submission = await signDepositPermits(key, plan);
      const res = await submitDeposit(token, wallet.id, amt, submission);
      ownerCtl.clearInputs();
      setAmount('');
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
    <div className="deposit">
      <h3 className="deposit__heading">Deposit to Hyperliquid</h3>
      <p className="deposit__hint">
        Bridge USDC from this wallet’s Arbitrum balance onto its own Hyperliquid account. Gasless — the
        relayer pays the gas and skims a flat ~$1 fee, so this wallet never needs ETH. Signed in your
        browser; the owner key never leaves this tab.
      </p>

      {done && (
        <div className="deposit__done">
          Deposited <strong>${done.deposited_usd.toFixed(2)}</strong> to Hyperliquid (${done.fee_usd.toFixed(2)} fee).{' '}
          {done.first_deposit && <span>One-time setup done. </span>}
          <a href={txHref(done.bridge_tx)} target="_blank" rel="noreferrer">
            view tx ↗
          </a>
        </div>
      )}
      {error && <div className="deposit__error">{error}</div>}

      {plan ? (
        <div className="deposit__review">
          <p>
            Bridge <strong>${amt.toFixed(2)}</strong> from <strong>{wallet.label || 'this wallet'}</strong>’s
            Arbitrum USDC → its own Hyperliquid account. A <strong>${plan.fee_usd.toFixed(2)}</strong> fee comes
            out; <strong>${plan.deposited_usd.toFixed(2)}</strong> lands on HL, tradeable.
            {plan.need_setup && ' Includes a one-time setup signature (first deposit for this wallet).'} Signed
            in your browser — the owner key never leaves this tab.
          </p>
          <div className="deposit__actions">
            <button className="deposit__confirm" onClick={confirm} disabled={busy !== null}>
              {busy === 'submitting' ? 'Bridging…' : 'Confirm & deposit'}
            </button>
            <button
              className="deposit__cancel"
              onClick={() => setPlan(null)}
              disabled={busy !== null}
            >
              Back
            </button>
          </div>
        </div>
      ) : (
        <form
          className="deposit__form"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid && busy === null) void review();
          }}
        >
          <label className="deposit__field">
            <span>Amount ($ total, fee included)</span>
            <input
              type="number"
              min={String(MIN_TOTAL)}
              step="1"
              placeholder="e.g. 20"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          {amount.trim() && amt < MIN_TOTAL && (
            <div className="deposit__note">Minimum ${MIN_TOTAL} (must leave $5 on HL after the ~$1 fee).</div>
          )}
          <OwnerKeyFields ctl={ownerCtl} />
          <button type="submit" className="deposit__review-btn" disabled={!valid || busy !== null}>
            {busy === 'preparing' ? 'Checking…' : 'Review deposit'}
          </button>
        </form>
      )}
    </div>
  );
}
