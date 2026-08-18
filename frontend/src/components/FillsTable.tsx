import { useEffect, useState } from 'react';
import { getFills, type Fill } from '../api/portfolio';
import { formatUSD } from '../format';
import './FillsTable.css';

type FillsTableProps = {
  accounts: string[];
  refreshKey: number;
};

export function FillsTable({ accounts, refreshKey }: FillsTableProps) {
  const [account, setAccount] = useState<string>('');
  const [fills, setFills] = useState<Fill[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (accounts.length && !accounts.includes(account)) {
      setAccount(accounts[0]);
    }
  }, [accounts, account]);

  useEffect(() => {
    if (!account) return;
    let cancelled = false;
    getFills(account, 25)
      .then((rows) => {
        if (!cancelled) setFills(rows);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [account, refreshKey]);

  return (
    <div className="fills-table">
      <div className="fills-table__header">
        <span className="fills-table__title">Recent fills</span>
        <select value={account} onChange={(e) => setAccount(e.target.value)}>
          {accounts.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
      </div>
      {error && <div className="fills-table__status fills-table__status--error">{error}</div>}
      {!error && (
        <div className="fills-table__scroll">
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Coin</th>
                <th>Dir</th>
                <th className="num">Price</th>
                <th className="num">Size</th>
                <th className="num">Fee</th>
                <th className="num">Closed PnL</th>
              </tr>
            </thead>
            <tbody>
              {fills.map((f) => (
                <tr key={f.tid}>
                  <td>{new Date(f.time_ms).toLocaleString()}</td>
                  <td>{f.coin}</td>
                  <td>{f.dir}</td>
                  <td className="num">{f.px}</td>
                  <td className="num">{f.sz}</td>
                  <td className="num">{formatUSD(f.fee)}</td>
                  <td className={`num ${f.closed_pnl > 0 ? 'good' : f.closed_pnl < 0 ? 'bad' : ''}`}>
                    {formatUSD(f.closed_pnl)}
                  </td>
                </tr>
              ))}
              {fills.length === 0 && (
                <tr>
                  <td colSpan={7} className="fills-table__empty">
                    no fills
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
