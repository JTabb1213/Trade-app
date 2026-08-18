import { useEffect, useRef, useState } from 'react';
import {
  AreaSeries,
  CandlestickSeries,
  createChart,
  HistogramSeries,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from 'lightweight-charts';
import {
  fetchCandles,
  fetchSymbols,
  RANGES,
  type Candle,
  type Range,
  type SymbolInfo,
} from '../api/candles';
import { fetchPrices } from '../api/prices';
import { fetchFunding } from '../api/funding';
import { TradeSheet } from './TradeSheet';
import { AssetActivityPanel } from './AssetActivityPanel';
import { SymbolPicker } from './SymbolPicker';
import './MarketChart.css';

// MarketChart — a Robinhood-style chart. BARS come from the local candle store (GET /candles, backfilled from
// Binance + kept current by aa-candle-collector); the LIVE TIP — headline price + still-forming newest bar —
// is animated from the live HL feed (GET /prices) polled every few seconds. The coin list is driven by the
// backend (GET /symbols), so adding coins is a server change only. Line/Candles toggle swaps the price series.
// Rendered with TradingView Lightweight Charts (v5). Public (login-less).

const UP = '#26a69a';
const DOWN = '#ef5350';
type ChartType = 'candles' | 'line';

function fmt(p: number): string {
  if (!isFinite(p)) return '—';
  if (p >= 1000) return p.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (p >= 1) return p.toFixed(3);
  if (p >= 0.01) return p.toFixed(5);
  return p.toPrecision(4);
}

// HL funding is an HOURLY rate as a decimal (0.0000125 = 0.00125%/hr). Show it as a signed percent.
function fundingPct(f: number): string {
  const hourly = f * 100;
  return `${hourly >= 0 ? '+' : '−'}${Math.abs(hourly).toFixed(4)}%`;
}

// symbol/onSymbolChange are optional: when App drives them (so a holding elsewhere can deep-link into the
// chart) the picker is controlled; standalone, MarketChart keeps its own state.
export function MarketChart({
  symbol: symbolProp,
  onSymbolChange,
}: {
  symbol?: string;
  onSymbolChange?: (s: string) => void;
} = {}) {
  const [symbols, setSymbols] = useState<SymbolInfo[]>([]);
  const [symbolInner, setSymbolInner] = useState('BTC');
  const symbol = symbolProp ?? symbolInner;
  const setSymbol = (s: string) => {
    setSymbolInner(s);
    onSymbolChange?.(s);
  };
  const [range, setRange] = useState<Range>('1D');
  const [chartType, setChartType] = useState<ChartType>('candles');
  const [live, setLive] = useState<number | null>(null);
  const [funding, setFunding] = useState<number | null>(null);
  const [firstOpen, setFirstOpen] = useState<number | null>(null);
  const [lastClose, setLastClose] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [tradeOpen, setTradeOpen] = useState(false);
  const [activityKey, setActivityKey] = useState(0); // bump to force the position/history panel to re-read

  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const areaRef = useRef<ISeriesApi<'Area'> | null>(null);
  const volRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const lastBarRef = useRef<Candle | null>(null);
  // Once the user picks a chart type, stop auto-choosing for this symbol. Reset on symbol change so each
  // asset re-adapts (a thin ETF like EWJ auto-shows as a Line; a liquid coin stays Candles).
  const userChoseTypeRef = useRef(false);

  const hl = symbols.find((s) => s.canonical === symbol)?.hl ?? symbol;

  useEffect(() => {
    userChoseTypeRef.current = false;
  }, [symbol]);

  // Load the coin list once; default to BTC if present.
  useEffect(() => {
    fetchSymbols()
      .then((r) => {
        setSymbols(r.symbols);
        if (r.symbols.length && !r.symbols.some((s) => s.canonical === 'BTC')) setSymbol(r.symbols[0].canonical);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  // Build the chart once (candlestick + area + volume series; visibility toggled by chartType).
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = createChart(el, {
      width: el.clientWidth,
      height: 420,
      layout: { background: { color: 'transparent' }, textColor: '#8a8f98' },
      grid: { vertLines: { visible: false }, horzLines: { color: 'rgba(140,140,150,0.12)' } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false, timeVisible: true },
    });
    const candle = chart.addSeries(CandlestickSeries, {
      upColor: UP,
      downColor: DOWN,
      wickUpColor: UP,
      wickDownColor: DOWN,
      borderVisible: false,
    });
    const area = chart.addSeries(AreaSeries, {
      lineColor: UP,
      topColor: 'rgba(38,166,154,0.30)',
      bottomColor: 'rgba(38,166,154,0.0)',
      lineWidth: 2,
      visible: false,
    });
    const vol = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol' });
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    chartRef.current = chart;
    candleRef.current = candle;
    areaRef.current = area;
    volRef.current = vol;

    const ro = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth }));
    ro.observe(el);
    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, []);

  // Toggle which price series is visible.
  useEffect(() => {
    candleRef.current?.applyOptions({ visible: chartType === 'candles' });
    areaRef.current?.applyOptions({ visible: chartType === 'line' });
  }, [chartType]);

  // Load the bars whenever symbol or range changes.
  useEffect(() => {
    let cancelled = false;
    setError(null);
    lastBarRef.current = null; // stop the live-tip poll writing the NEW symbol's price onto the OLD symbol's last bar
    setLive(null); // and drop the old symbol's headline price until the new feed answers
    fetchCandles(symbol, range)
      .then((res) => {
        if (cancelled || !candleRef.current || !areaRef.current || !volRef.current) return;
        const t = (c: Candle) => Math.floor(c.open_time / 1000) as UTCTimestamp;
        candleRef.current.setData(
          res.candles.map((c) => ({ time: t(c), open: c.open, high: c.high, low: c.low, close: c.close })),
        );
        areaRef.current.setData(res.candles.map((c) => ({ time: t(c), value: c.close })));
        volRef.current.setData(
          res.candles.map((c) => ({
            time: t(c),
            value: c.volume,
            color: c.close >= c.open ? 'rgba(38,166,154,0.4)' : 'rgba(239,83,80,0.4)',
          })),
        );
        chartRef.current?.timeScale().fitContent();
        lastBarRef.current = res.candles[res.candles.length - 1] ?? null;
        setFirstOpen(res.candles[0]?.open ?? null);
        setLastClose(res.candles[res.candles.length - 1]?.close ?? null);
        // Illiquid assets (e.g. the EWJ/EWY stock-perps) have long runs of no-trade bars that render as
        // flat "dotty" dashes; a line reads far better. Auto-pick line when most bars are flat — unless the
        // user has already chosen a type for this symbol.
        if (!userChoseTypeRef.current && res.candles.length >= 10) {
          const flat = res.candles.filter((c) => c.high === c.low).length / res.candles.length;
          setChartType(flat > 0.35 ? 'line' : 'candles');
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, range]);

  // Poll the live feed for the tip: headline number + animate the newest bar/point.
  useEffect(() => {
    let stop = false;
    async function poll() {
      try {
        const res = await fetchPrices([hl]);
        if (stop) return;
        setStale(res.age_secs != null && res.age_secs > 30);
        const raw = res.mids[hl];
        const px = raw !== undefined ? Number(raw) : null;
        if (px == null || !isFinite(px)) return;
        setLive(px);
        const lb = lastBarRef.current;
        if (!lb) return;
        const time = Math.floor(lb.open_time / 1000) as UTCTimestamp;
        candleRef.current?.update({
          time,
          open: lb.open,
          high: Math.max(lb.high, px),
          low: Math.min(lb.low, px),
          close: px,
        });
        areaRef.current?.update({ time, value: px });
      } catch {
        /* transient network blip — keep polling */
      }
    }
    poll();
    const id = setInterval(poll, 4000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }, [hl]);

  // Funding rate for the tip (perps only — spot/non-perp symbols return nothing). It changes hourly, so a
  // 60s refresh is ample; reset to null on symbol change so a non-perp doesn't show a stale rate.
  useEffect(() => {
    let stop = false;
    async function pull() {
      try {
        const res = await fetchFunding([hl]);
        if (stop) return;
        const f = res.funding[hl];
        setFunding(f !== undefined && isFinite(f) ? f : null);
      } catch {
        /* transient — keep the last value */
      }
    }
    setFunding(null);
    pull();
    const id = setInterval(pull, 60000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }, [hl]);

  const headline = live ?? lastClose;
  const change = headline != null && firstOpen != null ? headline - firstOpen : null;
  const pct = change != null && firstOpen ? (change / firstOpen) * 100 : null;
  const up = (change ?? 0) >= 0;

  return (
    <div className="chart">
      <div className="chart__head">
        <SymbolPicker symbols={symbols} value={symbol} onChange={setSymbol} />
        <div className="chart__price">
          <span className="chart__px">${headline != null ? fmt(headline) : '—'}</span>
          {change != null && (
            <span className={`chart__chg ${up ? 'up' : 'down'}`}>
              {up ? '▲' : '▼'} {fmt(Math.abs(change))} {pct != null && `(${pct.toFixed(2)}%)`}
            </span>
          )}
          <span className="chart__range-note">over {range}</span>
          {funding != null && (
            <span
              className={`chart__funding ${funding >= 0 ? 'pos' : 'neg'}`}
              title={`Hourly funding · ${funding >= 0 ? 'longs pay shorts' : 'shorts pay longs'} · ~${(
                funding *
                24 *
                365 *
                100
              ).toFixed(1)}%/yr`}
            >
              Funding {fundingPct(funding)}/hr
            </span>
          )}
          {stale && <span className="chart__stale">● live feed stale</span>}
        </div>
        <div className="chart__type">
          <button
            className={`chart__type-btn${chartType === 'candles' ? ' is-active' : ''}`}
            onClick={() => {
              userChoseTypeRef.current = true;
              setChartType('candles');
            }}
          >
            Candles
          </button>
          <button
            className={`chart__type-btn${chartType === 'line' ? ' is-active' : ''}`}
            onClick={() => {
              userChoseTypeRef.current = true;
              setChartType('line');
            }}
          >
            Line
          </button>
        </div>
        <button className="chart__trade" onClick={() => setTradeOpen(true)}>
          Trade
        </button>
      </div>
      {error && <div className="chart__error">{error}</div>}
      <div className="chart__canvas" ref={containerRef} />
      <div className="chart__ranges">
        {RANGES.map((r) => (
          <button
            key={r}
            className={`chart__range${r === range ? ' is-active' : ''}`}
            onClick={() => setRange(r)}
          >
            {r}
          </button>
        ))}
      </div>

      <AssetActivityPanel canonical={symbol} refreshKey={activityKey} />

      <TradeSheet
        open={tradeOpen}
        onClose={() => setTradeOpen(false)}
        canonical={symbol}
        hl={hl}
        price={headline}
        onTraded={() => setActivityKey((k) => k + 1)}
      />
    </div>
  );
}
