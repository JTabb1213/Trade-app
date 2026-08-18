import { useEffect, useState, type ReactNode } from 'react';
import { listWallets, type Wallet } from '../api/wallets';
import { useOwnerKey } from './useOwnerKey';
import { Sheet } from './Sheet';
import { DepositPanel } from './DepositPanel';
import { SendPanel } from './SendPanel';
import { WithdrawPanel } from './WithdrawPanel';
import { ReceivePanel } from './ReceivePanel';
import { TradeToggle } from './TradeToggle';
import './DomainActions.css';

// DomainActions — the money-move + trading buttons that live UNDER a domain tile (Cash / Perps), scoped to
// the sub-account you're viewing. Each domain exposes only what makes sense: Cash can Receive / Send / Fund a
// perp account; Perps can Add funds / Move to cash / Enable trading (no "Send" — a perp isn't a transferable
// asset). Enabling trading needs the HL account funded first (approving an agent requires an activated
// account), so if the selected wallet's perp balance is $0 we show a "fund first" prompt instead of the
// approve flow. Actions run on the sub-account's wallet; a small source picker appears only if it holds more
// than one. Reuses the existing browser-signed panels + TradeToggle.

type ActionKey = 'receive' | 'send' | 'fund' | 'withdraw' | 'trade';
type Def = { key: ActionKey; label: string; icon: ReactNode };

function icon(path: ReactNode): ReactNode {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      {path}
    </svg>
  );
}
const IC: Record<ActionKey, ReactNode> = {
  receive: icon(<path d="M12 5v14M5 12l7 7 7-7" />),
  send: icon(<path d="M22 2 11 13M22 2l-7 20-4-9-9-4 20-7z" />),
  fund: icon(<path d="M4 12h12M10 6l6 6-6 6M20 5v14" />),
  withdraw: icon(<path d="M12 15V3M8 7l4-4 4 4M4 21h16" />),
  trade: icon(<path d="M13 2 3 14h7l-1 8 10-12h-7l1-8z" />),
};

const CASH: Def[] = [
  { key: 'receive', label: 'Receive', icon: IC.receive },
  { key: 'send', label: 'Send', icon: IC.send },
  { key: 'fund', label: 'Fund perp', icon: IC.fund },
];

export function DomainActions({
  domain,
  addresses,
  token,
  onRefresh,
  perpValueByAddress,
}: {
  domain: 'cash' | 'perps';
  addresses: string[];
  token: string;
  onRefresh: () => void;
  perpValueByAddress?: Record<string, number>; // address(lowercased) → perp-account value, for the fund gate
}) {
  const [wallets, setWallets] = useState<Wallet[]>([]);
  const [selId, setSelId] = useState<number | null>(null);
  const [sheet, setSheet] = useState<ActionKey | null>(null);
  const [fundFirst, setFundFirst] = useState(false);

  const addrKey = addresses.map((a) => a.toLowerCase()).sort().join(',');
  useEffect(() => {
    let stop = false;
    const inScope = new Set(addrKey ? addrKey.split(',') : []);
    listWallets(token).then(
      (ws) => {
        if (stop) return;
        const mine = ws.filter((w) => w.address && inScope.has(w.address.toLowerCase()));
        setWallets(mine);
        setSelId((prev) => (prev && mine.some((w) => w.id === prev) ? prev : mine[0]?.id ?? null));
      },
      () => {},
    );
    return () => {
      stop = true;
    };
  }, [token, addrKey]);

  const selected = wallets.find((w) => w.id === selId) ?? null;
  // Hook must run every render; keys to the selected wallet (empty when none — safe no-op).
  const ownerCtl = useOwnerKey(selected?.address ?? '');

  // No owned wallet in scope (e.g. view-only) → no actions to offer.
  if (wallets.length === 0) return null;

  const defs: Def[] =
    domain === 'cash'
      ? CASH
      : [
          { key: 'fund', label: 'Add funds', icon: IC.fund },
          { key: 'withdraw', label: 'Move to cash', icon: IC.withdraw },
          { key: 'trade', label: selected?.trade_enabled ? 'Manage trading' : 'Enable trading', icon: IC.trade },
        ];

  const done = () => {
    onRefresh();
    setSheet(null);
  };

  function onAction(key: ActionKey) {
    if (!selected) return;
    // Enabling trading needs the HL account funded first — gate it (skip the gate if it's already enabled,
    // i.e. "Manage trading" to disable).
    if (key === 'trade' && !selected.trade_enabled) {
      const perp = perpValueByAddress?.[selected.address.toLowerCase()] ?? 0;
      if (perp <= 0) {
        setFundFirst(true);
        return;
      }
    }
    setSheet(key);
  }

  const picker =
    wallets.length > 1 ? (
      <label className="dact__picker">
        <span>From wallet</span>
        <select value={selId ?? ''} onChange={(e) => setSelId(Number(e.target.value))}>
          {wallets.map((w) => (
            <option key={w.id} value={w.id}>
              {(w.label || 'Wallet') + ' · ' + w.address.slice(0, 6) + '…' + w.address.slice(-4)}
            </option>
          ))}
        </select>
      </label>
    ) : null;

  return (
    <>
      <div className="dact">
        {defs.map((d) => (
          <button key={d.key} className="dact__btn" onClick={() => onAction(d.key)} disabled={!selected}>
            <span className="dact__circ">{d.icon}</span>
            <span>{d.label}</span>
          </button>
        ))}
      </div>

      {selected && (
        <>
          <Sheet open={sheet === 'receive'} onClose={() => setSheet(null)}>
            {picker}
            <ReceivePanel wallet={selected} />
          </Sheet>
          <Sheet open={sheet === 'send'} onClose={() => setSheet(null)}>
            {picker}
            <SendPanel token={token} wallet={selected} ownerCtl={ownerCtl} onDone={done} />
          </Sheet>
          <Sheet open={sheet === 'fund'} onClose={() => setSheet(null)}>
            {picker}
            <DepositPanel token={token} wallet={selected} ownerCtl={ownerCtl} onDone={done} />
          </Sheet>
          <Sheet open={sheet === 'withdraw'} onClose={() => setSheet(null)}>
            {picker}
            <WithdrawPanel token={token} wallet={selected} ownerCtl={ownerCtl} onDone={done} />
          </Sheet>
          <Sheet open={sheet === 'trade'} onClose={() => setSheet(null)}>
            {picker}
            <TradeToggle
              token={token}
              wallet={selected}
              ownerCtl={ownerCtl}
              defaultOpen={!selected.trade_enabled}
              onChanged={(w) => {
                setWallets((ws) => ws.map((x) => (x.id === w.id ? w : x)));
                onRefresh();
              }}
            />
          </Sheet>
          <Sheet open={fundFirst} onClose={() => setFundFirst(false)} title="Fund your perp account first">
            <div className="dact__note">
              <p>
                You need funds in your perp account before you can enable trading — approving a trading agent
                requires an activated Hyperliquid account. Add funds first, then come back to enable it.
              </p>
              <button
                className="dact__note-btn"
                onClick={() => {
                  setFundFirst(false);
                  setSheet('fund');
                }}
              >
                Add funds
              </button>
            </div>
          </Sheet>
        </>
      )}
    </>
  );
}
