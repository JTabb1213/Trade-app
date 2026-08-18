import { useEffect, useMemo, useRef, useState } from 'react';
import type { SymbolInfo } from '../api/candles';
import './SymbolPicker.css';

// SymbolPicker — a real search combobox for the Markets asset selector (replaces the raw <select>). A button
// shows the current symbol; clicking opens a search input + a category-grouped, filtered result list with
// full keyboard nav (↑/↓/Enter/Esc) and click-to-select. Controlled: parent owns the selected canonical.

const GROUPS: { key: string; label: string }[] = [
  { key: 'crypto', label: 'Crypto' },
  { key: 'stocks', label: 'Stocks' },
  { key: 'etfs', label: 'ETFs' },
  { key: 'commodities', label: 'Commodities' },
];

const catOf = (s: SymbolInfo) => s.category ?? 'crypto';

export function SymbolPicker({
  symbols,
  value,
  onChange,
}: {
  symbols: SymbolInfo[];
  value: string;
  onChange: (canonical: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0); // highlighted index into the flat filtered list
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  // Filter (by ticker), then keep group order — flat list drives keyboard nav; `groups` drives rendering.
  const { flat, groups } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matches = symbols.filter((s) => !q || s.canonical.toLowerCase().includes(q));
    const flatList: SymbolInfo[] = [];
    const grouped: { label: string; items: SymbolInfo[] }[] = [];
    for (const g of GROUPS) {
      const items = matches.filter((s) => catOf(s) === g.key);
      if (items.length) {
        grouped.push({ label: g.label, items });
        flatList.push(...items);
      }
    }
    // anything with an unknown category still shows (folded under Crypto's absence-safe fallback)
    const known = new Set(GROUPS.map((g) => g.key));
    const rest = matches.filter((s) => !known.has(catOf(s)));
    if (rest.length) {
      grouped.push({ label: 'Other', items: rest });
      flatList.push(...rest);
    }
    return { flat: flatList, groups: grouped };
  }, [symbols, query]);

  // Reset highlight to the top whenever the filtered set changes.
  useEffect(() => setActive(0), [query, open]);

  // Focus the search box on open; close on outside click.
  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  // Keep the highlighted row scrolled into view.
  useEffect(() => {
    if (!open) return;
    listRef.current?.querySelector<HTMLElement>('[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [active, open]);

  const choose = (canonical: string) => {
    onChange(canonical);
    setOpen(false);
    setQuery('');
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActive((a) => Math.min(a + 1, flat.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (flat[active]) choose(flat[active].canonical);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      setOpen(false);
    }
  };

  return (
    <div className="sympicker" ref={rootRef}>
      <button
        type="button"
        className="sympicker__btn"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <span className="sympicker__cur">{value}</span>
        <span className="sympicker__chev" aria-hidden="true">▾</span>
      </button>

      {open && (
        <div className="sympicker__panel" role="dialog">
          <input
            ref={inputRef}
            className="sympicker__search"
            placeholder="Search assets…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onKeyDown}
            aria-label="Search assets"
          />
          <div className="sympicker__list" ref={listRef} role="listbox">
            {flat.length === 0 ? (
              <div className="sympicker__none">No assets match “{query}”.</div>
            ) : (
              groups.map((g) => (
                <div key={g.label} className="sympicker__group">
                  <div className="sympicker__group-label">{g.label}</div>
                  {g.items.map((s) => {
                    const idx = flat.indexOf(s);
                    return (
                      <button
                        type="button"
                        key={s.canonical}
                        role="option"
                        aria-selected={s.canonical === value}
                        data-active={idx === active}
                        className={`sympicker__opt${s.canonical === value ? ' is-selected' : ''}${
                          idx === active ? ' is-active' : ''
                        }`}
                        onMouseEnter={() => setActive(idx)}
                        onClick={() => choose(s.canonical)}
                      >
                        {s.canonical}
                      </button>
                    );
                  })}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
