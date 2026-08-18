import { AccountCard } from './AccountCard';
import { FillsTable } from './FillsTable';

type OverviewTabProps = {
  accounts: string[];
  refreshKey: number;
};

// The wallet-reality view: each account's live equity + its real closed-fill stats + a fills blotter.
export function OverviewTab({ accounts, refreshKey }: OverviewTabProps) {
  return (
    <>
      <div className="app__cards">
        {accounts.map((a) => (
          <AccountCard key={a} account={a} refreshKey={refreshKey} />
        ))}
      </div>
      {accounts.length > 0 && <FillsTable accounts={accounts} refreshKey={refreshKey} />}
    </>
  );
}
