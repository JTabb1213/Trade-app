import { useEffect, useState } from 'react';
import { loadSession } from '../api/auth';
import { getCoinActivity, type CoinActivity } from '../api/meActivity';
import { RoundTripsTable } from './ActivityTables';
import './AssetActivityPanel.css';

// AssetActivityPanel — under the Markets chart, YOUR position + trade history in this asset, aggregated
// across your wallets. Reads the LOCAL activity mirror (api/meActivity -> the aa-portfolio-collector's
// store), so it's a fast local read, not a live HL call — the chart renders instantly and this fills in.
// Session-gated: hidden when logged out, and hidden once loaded if you have no position and no trades in
// this asset (so it never clutters a coin you don't hold). Reuses RoundTripsTable (the exact OPEN row with
// entry/exit fee, funding, net + %P&L).
export function AssetActivityPanel({
  canonical,
  refreshKey = 0,
}: {
  canonical: string;
  refreshKey?: number; // bump from the parent (e.g. after a trade) to re-read the local mirror immediately
}) {
  const session = loadSession();
  const token = session && !session.offline ? session.token : null;
  const [data, setData] = useState<CoinActivity | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let stop = false;
    // Keep the current data visible on a refresh-triggered re-read (only blank it when the asset changes),
    // so a post-trade refresh doesn't flash "Loading…".
    setErr(null);
    getCoinActivity(token, canonical).then(
      (d) => !stop && setData(d),
      (e) => !stop && setErr(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      stop = true;
    };
  }, [token, canonical, refreshKey]);

  // Blank the panel when the ASSET changes (not on a refresh bump).
  useEffect(() => {
    setData(null);
  }, [canonical]);

  if (!token) return null;

  const hasPos = (data?.open_positions.length ?? 0) > 0;
  const hasTrades = (data?.round_trips.length ?? 0) > 0;
  // Loaded, and nothing here for this asset → don't show the panel at all.
  if (data && !hasPos && !hasTrades) return null;

  return (
    <div className="assetact">
      <section className="assetact__section">
        <h3 className="assetact__heading">Position</h3>
        {data ? (
          <RoundTripsTable trips={data.open_positions} emptyText={`No open ${canonical} position.`} position />
        ) : err ? (
          <p className="assetact__empty">Couldn’t load your position: {err}</p>
        ) : (
          <p className="assetact__empty">Loading…</p>
        )}
      </section>

      {(hasTrades || !data) && (
        <section className="assetact__section">
          <h3 className="assetact__heading">Trade history</h3>
          {data ? (
            <RoundTripsTable trips={data.round_trips} emptyText={`No ${canonical} trades yet.`} />
          ) : (
            <p className="assetact__empty">Loading…</p>
          )}
        </section>
      )}
    </div>
  );
}
