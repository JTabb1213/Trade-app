import { useState } from 'react';
import { lastUsername, login, saveSession, signup, type Session } from '../api/auth';
import './LoginPanel.css';

type LoginPanelProps = {
  onAuthenticated: (session: Session) => void;
};

export function LoginPanel({ onAuthenticated }: LoginPanelProps) {
  const [mode, setMode] = useState<'login' | 'signup'>('login');
  // Prefill the last-used username so a reload (which locks the vault) only needs the password.
  const [username, setUsername] = useState(lastUsername);
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // The server deliberately can't tell "no account" from "wrong password" (anti-enumeration, see auth.py), so
  // on ANY failed sign-in we surface a friendly create-account prompt — which is exactly when someone whose
  // account "wasn't created under that" needs it.
  const [offerCreate, setOfferCreate] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    setOfferCreate(false);
    try {
      const auth = mode === 'login' ? await login(username, password) : await signup(username, password);
      saveSession(auth);
      onAuthenticated(auth);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (mode === 'login' && /invalid username or password/i.test(msg)) {
        setOfferCreate(true); // couldn't sign in → offer to create an account (or fix the password)
      } else if (mode === 'signup' && /(\b409\b|taken|exists|already)/i.test(msg)) {
        setError('That username is already taken — try signing in instead.');
      } else {
        setError(msg);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="login-panel">
      <form className="login-panel__form" onSubmit={handleSubmit}>
        <h2>{mode === 'login' ? 'Sign in' : 'Create account'}</h2>
        <label>
          Username
          <input
            type="text"
            value={username}
            onChange={(e) => {
              setUsername(e.target.value);
              setOfferCreate(false);
            }}
            autoFocus
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        {error && <div className="login-panel__error">{error}</div>}
        {offerCreate && mode === 'login' && (
          <div className="login-panel__offer">
            <p className="login-panel__offer-text">
              Couldn’t sign in. If you already have an account, check your password — otherwise create one.
            </p>
            <button
              type="button"
              className="login-panel__offer-btn"
              onClick={() => {
                setMode('signup');
                setOfferCreate(false);
                setError(null);
              }}
            >
              Create an account{username.trim() ? ` for “${username.trim()}”` : ''}
            </button>
          </div>
        )}
        <button type="submit" disabled={submitting}>
          {submitting ? (
            <span className="login-panel__loading">
              <span className="login-panel__spinner" />
              Please wait…
            </span>
          ) : mode === 'login' ? (
            'Sign in'
          ) : (
            'Create account'
          )}
        </button>
        {submitting && (
          <p className="login-panel__note">Securely deriving your keys — this can take a few seconds.</p>
        )}
        <button
          type="button"
          className="login-panel__toggle"
          onClick={() => {
            setMode(mode === 'login' ? 'signup' : 'login');
            setError(null);
            setOfferCreate(false);
          }}
        >
          {mode === 'login' ? "Don't have an account? Create one" : 'Already have an account? Sign in'}
        </button>
      </form>
    </div>
  );
}
