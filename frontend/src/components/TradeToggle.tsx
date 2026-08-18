import { useState } from 'react';
import { removeTradeKey, setTradeKey, type Wallet } from '../api/wallets';
import { approveAgentInBrowser } from '../keystore/hl';
import { OwnerKeyFields } from './OwnerKeyForm';
import type { OwnerKeyController } from './useOwnerKey';

// TradeToggle — the "Enable trading" control for one saved wallet. Two ways to give the dashboard authority
// to place/close trades, both ending in a stored TRADE-ONLY agent key (can never withdraw or transfer):
//   • "Approve for me" (default) — the owner key is signed IN YOUR BROWSER (see OwnerKeyForm) to approve a
//     fresh 'dashboard' agent on Hyperliquid. Only the resulting trade-only agent key is sent to the server.
//   • "I have an agent key" — paste an agent key you already approved in the HL UI; the backend validates
//     it's an approved agent for the address before storing it.
// Enabling trading is SEPARATE from activating the HL account and from whatever agent your bots use — HL
// allows multiple named agents, so this sits alongside a bot's agent without touching it.

// An HL agent key: 0x + 64 hex (0x optional). Masked on input; never logged.
const KEY_RE = /^(0x)?[0-9a-fA-F]{64}$/;

type Mode = 'owner' | 'agent';

export function TradeToggle({
  token,
  wallet,
  ownerCtl,
  onChanged,
  defaultOpen = false,
}: {
  token: string;
  wallet: Wallet;
  ownerCtl: OwnerKeyController;
  onChanged: (updated: Wallet) => void;
  defaultOpen?: boolean; // start with the approve form open (used when launched from its own sheet)
}) {
  const [showForm, setShowForm] = useState(defaultOpen);
  const [mode, setMode] = useState<Mode>('owner');
  const [agentKey, setAgentKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const agentKeyValid = KEY_RE.test(agentKey.trim());

  function reset() {
    setShowForm(false);
    setError(null);
    setAgentKey('');
    ownerCtl.clearInputs();
  }

  // Store the resulting trade-only agent key on the server (backend re-validates it's an approved agent).
  async function storeAgent(key: string) {
    const updated = await setTradeKey(token, wallet.id, key);
    reset();
    onChanged(updated);
  }

  async function handleOwnerSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const key = await ownerCtl.ensureUnlocked();
      const { agentKey: fresh } = await approveAgentInBrowser(key);
      await storeAgent(fresh);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleAgentSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!agentKeyValid) return;
    setBusy(true);
    setError(null);
    try {
      await storeAgent(agentKey.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDisable() {
    setBusy(true);
    setError(null);
    try {
      const updated = await removeTradeKey(token, wallet.id);
      onChanged(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="tradetoggle">
      {wallet.trade_enabled ? (
        <div className="tradetoggle__on">
          <span className="tradetoggle__badge">● Trading enabled</span>
          <span className="tradetoggle__note">agent key stored — trade-only, can’t withdraw</span>
          <button className="tradetoggle__disable" onClick={handleDisable} disabled={busy}>
            {busy ? '…' : 'Disable'}
          </button>
        </div>
      ) : showForm ? (
        <form
          className="tradetoggle__form"
          onSubmit={mode === 'owner' ? handleOwnerSubmit : handleAgentSubmit}
        >
          <div className="tradetoggle__modes" role="tablist">
            <button
              type="button"
              className={`tradetoggle__mode${mode === 'owner' ? ' tradetoggle__mode--active' : ''}`}
              onClick={() => {
                setMode('owner');
                setError(null);
              }}
            >
              Approve for me
            </button>
            <button
              type="button"
              className={`tradetoggle__mode${mode === 'agent' ? ' tradetoggle__mode--active' : ''}`}
              onClick={() => {
                setMode('agent');
                setError(null);
              }}
            >
              I have an agent key
            </button>
          </div>

          {mode === 'owner' ? (
            <>
              <OwnerKeyFields ctl={ownerCtl} />
              <div className="tradetoggle__actions">
                <button type="submit" className="tradetoggle__save" disabled={busy || !ownerCtl.ready}>
                  {busy ? 'Approving…' : ownerCtl.hasKey ? 'Approve trading agent' : 'Import & approve'}
                </button>
                <button type="button" className="tradetoggle__cancel" onClick={reset}>
                  Cancel
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="tradetoggle__desc">
                Paste an agent key you already approved for this account in the Hyperliquid UI. It’s
                validated before storing.
              </p>
              <label className="tradetoggle__field">
                <span>HL agent (API) key — trade-only, cannot withdraw</span>
                <input
                  className="tradetoggle__input"
                  type="password"
                  placeholder="0x… (64 hex)"
                  value={agentKey}
                  onChange={(e) => setAgentKey(e.target.value)}
                  spellCheck={false}
                  autoComplete="off"
                  autoFocus
                />
              </label>
              {agentKey.trim() && !agentKeyValid && (
                <div className="tradetoggle__hint">Enter a 0x… private key (64 hex characters).</div>
              )}
              <div className="tradetoggle__actions">
                <button type="submit" className="tradetoggle__save" disabled={busy || !agentKeyValid}>
                  {busy ? 'Validating…' : 'Enable trading'}
                </button>
                <button type="button" className="tradetoggle__cancel" onClick={reset}>
                  Cancel
                </button>
              </div>
            </>
          )}
        </form>
      ) : (
        <button
          className="tradetoggle__enable"
          onClick={() => {
            setShowForm(true);
            setError(null);
          }}
        >
          Enable trading
        </button>
      )}
      {error && <div className="tradetoggle__error">{error}</div>}
    </div>
  );
}
