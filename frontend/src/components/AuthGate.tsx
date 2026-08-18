import { useState } from 'react';
import { canUnlock, consumeAddAccountFlag, type Session } from '../api/auth';
import { LoginPanel } from './LoginPanel';
import { UnlockPanel } from './UnlockPanel';

// AuthGate — the shared "you need to authenticate" gate for any tab that requires a session (My Wallets,
// Trade). A returning user (we know your username + you have a vault on this device) gets the lightweight
// UnlockPanel — just re-enter your master password to re-derive the vault key. Everyone else (new user, or
// "sign in as someone else") gets the full LoginPanel. Both hand back a Session via onAuthenticated.

export function AuthGate({ onAuthenticated }: { onAuthenticated: (s: Session) => void }) {
  // An "Add account" action from the account menu sets a one-shot flag so we land on the full login screen
  // (create / sign in as someone new) instead of the returning-user unlock screen.
  const [switchAccount, setSwitchAccount] = useState(() => consumeAddAccountFlag());
  if (canUnlock() && !switchAccount) {
    return <UnlockPanel onUnlocked={onAuthenticated} onSwitchAccount={() => setSwitchAccount(true)} />;
  }
  return <LoginPanel onAuthenticated={onAuthenticated} />;
}
