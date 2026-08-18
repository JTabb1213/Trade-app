import './StatTile.css';

type StatTileProps = {
  label: string;
  value: string;
  /** true = good (green), false = bad (red), undefined/null = neutral, no direction implied */
  deltaGood?: boolean | null;
};

export function StatTile({ label, value, deltaGood }: StatTileProps) {
  const valueClass =
    deltaGood === true ? 'stat-tile__value--good' : deltaGood === false ? 'stat-tile__value--bad' : '';

  return (
    <div className="stat-tile">
      <div className="stat-tile__label">{label}</div>
      <div className={`stat-tile__value ${valueClass}`}>{value}</div>
    </div>
  );
}
