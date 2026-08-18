// theme.ts — the light/dark controller. The user's choice is one of three: follow the OS ('system'), or pin
// 'light' / 'dark'. We stamp (or clear) data-theme on <html>; theme.css does the rest (see its header for the
// precedence rules). The choice persists in localStorage so it survives reloads, and initTheme() applies it
// before first paint (called from main.tsx) to avoid a flash of the wrong theme.

export type ThemePref = 'system' | 'light' | 'dark';

const KEY = 'aa_theme';

export function getThemePref(): ThemePref {
  const v = localStorage.getItem(KEY);
  return v === 'light' || v === 'dark' ? v : 'system';
}

function apply(pref: ThemePref): void {
  const root = document.documentElement;
  if (pref === 'system') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', pref);
}

export function setThemePref(pref: ThemePref): void {
  if (pref === 'system') localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, pref);
  apply(pref);
}

export function initTheme(): void {
  apply(getThemePref());
}

// The effective theme right now — 'light' or 'dark' — resolving 'system' against the OS. Handy for choosing
// an asset (e.g. a chart color) that CSS variables can't reach.
export function resolvedTheme(): 'light' | 'dark' {
  const pref = getThemePref();
  if (pref !== 'system') return pref;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}
