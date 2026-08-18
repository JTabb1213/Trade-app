import { useState } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import type { Wallet } from '../api/wallets';
import './ReceivePanel.css';

// ReceivePanel — the "add cash" side of the Cash tile: show this wallet's Arbitrum address so someone (or an
// exchange withdrawal) can send USDC to it. Pure display — receiving needs no signature; the collector picks
// the new balance up on its next cycle. Only the ADDRESS is shown (a public identifier) — never any key.

export function ReceivePanel({ wallet }: { wallet: Wallet }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(wallet.address);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked — the address is selectable in the box either way */
    }
  }

  return (
    <div className="withdraw">
      <h3 className="withdraw__heading">Receive USDC (Arbitrum)</h3>
      <p className="withdraw__hint">
        Send USDC on <strong>Arbitrum</strong> to this address to add cash to{' '}
        <strong>{wallet.label || 'this wallet'}</strong>. Only send USDC on Arbitrum — funds sent on another
        network can be lost. It’ll appear in your balance within a minute or two.
      </p>
      <div className="receive__qr">
        <QRCodeSVG value={wallet.address} size={172} level="M" marginSize={2} />
      </div>
      <div className="receive__box">
        <code className="receive__addr">{wallet.address}</code>
        <button className={`receive__copy${copied ? ' is-copied' : ''}`} onClick={copy}>
          {copied ? 'Copied ✓' : 'Copy'}
        </button>
      </div>
    </div>
  );
}
