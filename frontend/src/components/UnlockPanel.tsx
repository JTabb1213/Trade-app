import { useState } from 'react';
import { lastUsername, login, saveSession, type Session } from '../api/auth';
import './LoginPanel.css';

// UnlockPanel — the "vault locked" screen for a RETURNING user (see AuthGate). We already know your username;
// a reload wiped the in-memory vault key (by design — it never touches disk), so you just re-enter your
// master password to re-derive it. Under the hood this runs the normal login(), which BOTH rebuilds the vault
// key locally AND re-establishes your server session (a fresh token) — so nothing sensitive is persisted
// between reloads, yet the experience is "type password → you're back in". Bitwarden's lock model.

export function UnlockPanel({
  onUnlocked,
  onSwitchAccount,
}: {
  onUnlocked: (s: Session) => void;
  onSwitchAccount: () => void;
}) {
  const username = lastUsername();
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const auth = await login(username, password);
      saveSession(auth);
      onUnlocked(auth);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="login-panel">
      <form className="login-panel__form" onSubmit={handleSubmit}>
        <h2>Unlock your vault</h2>
        <p className="login-panel__sub">
          Signed in as <strong>{username}</strong>. Enter your master password to unlock your keys.
        </p>
        <label>
          Master password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoFocus
            required
          />
        </label>
        {error && <div className="login-panel__error">{error}</div>}
        <button type="submit" disabled={submitting}>
          {submitting ? (
            <span className="login-panel__loading">
              <span className="login-panel__spinner" />
              Unlocking…
            </span>
          ) : (
            'Unlock'
          )}
        </button>
        {submitting && (
          <p className="login-panel__note">Securely deriving your keys — this can take a few seconds.</p>
        )}
        <button type="button" className="login-panel__toggle" onClick={onSwitchAccount}>
          Not {username}? Sign in as someone else
        </button>
      </form>
    </div>
  );
}
