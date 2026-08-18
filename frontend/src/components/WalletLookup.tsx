import { useState } from 'react';
import './WalletLookup.css';
import { WalletDetail } from './WalletDetail';

// WalletLookup — type any wallet address and see its full read-only picture (subscription, balances,
// performance, activity). The heavy lifting lives in WalletDetail (also reused by the My Wallets tab);
// this component is just the search box + the deep-link (`/?address=0x…`) that prefills and runs it.

export function WalletLookup() {
  const initial = new URLSearchParams(window.location.search).get('address')?.trim() ?? '';
  const [input, setInput] = useState(initial);
  // `submitted` is the address currently displayed; the `nonce` lets re-clicking Look up on the SAME
  // address force a refetch (WalletDetail keys off it) rather than being a no-op.
  const [submitted, setSubmitted] = useState<string | null>(initial || null);
  const [nonce, setNonce] = useState(0);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const address = input.trim();
    if (!address) return;
    setSubmitted(address);
    setNonce((n) => n + 1);
  }

  return (
    <div className="wallet-lookup">
      <form className="wallet-lookup__search" onSubmit={handleSubmit}>
        <input
          className="wallet-lookup__input"
          type="text"
          placeholder="Wallet address (0x…)"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          spellCheck={false}
          autoComplete="off"
        />
        <button className="wallet-lookup__btn" type="submit" disabled={!input.trim()}>
          Look up
        </button>
      </form>

      {submitted && <WalletDetail key={`${submitted}#${nonce}`} address={submitted} />}
    </div>
  );
}
