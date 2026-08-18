import { KEY_RE, type OwnerKeyController } from './useOwnerKey';
import './MyWallets.css'; // the tradetoggle__* field styles this reuses

// OwnerKeyFields — the presentation for the shared owner-key flow (state/logic live in useOwnerKey.ts). With
// the session vault key already unlocked from login, there's no password here: either the key is already
// stored (nothing to do) or it needs a one-time paste to import. The owner key never leaves this tab.

export function OwnerKeyFields({ ctl }: { ctl: OwnerKeyController }) {
  const ownerKeyValid = KEY_RE.test(ctl.ownerKey.trim());

  if (ctl.hasKey) {
    return (
      <p className="tradetoggle__desc">
        This wallet’s owner key is stored (encrypted) in this browser and unlocked for your session — it
        signs this action locally.{' '}
        <button type="button" className="tradetoggle__linkbtn" onClick={ctl.forget}>
          Remove it from this device
        </button>
      </p>
    );
  }

  return (
    <>
      <p className="tradetoggle__desc">
        Paste this wallet’s OWNER key once. It’s encrypted into THIS browser under your account’s vault key
        (never sent to the server) and used to sign locally — no extra password, it’s unlocked by your login.
      </p>
      <label className="tradetoggle__field">
        <span>Account OWNER key — encrypted in this browser, never sent to the server</span>
        <input
          className="tradetoggle__input"
          type="password"
          placeholder="0x… (64 hex)"
          value={ctl.ownerKey}
          onChange={(e) => ctl.setOwnerKey(e.target.value)}
          spellCheck={false}
          autoComplete="off"
          autoFocus
        />
      </label>
      {ctl.ownerKey.trim() && !ownerKeyValid && (
        <div className="tradetoggle__hint">Enter a 0x… private key (64 hex characters).</div>
      )}
    </>
  );
}
