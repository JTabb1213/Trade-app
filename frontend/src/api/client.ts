// client.ts — bare fetch wrapper. Domain modules (hyperliquid.ts, portfolio.ts) build on this;
// nothing else in the app should call fetch() directly.

const API_BASE: string = import.meta.env.VITE_API_BASE ?? 'http://127.0.0.1:8000';

// A failed HTTP response, surfaced as a real error type so callers can (a) show a CLEAN, user-facing message
// (`.message` is the server's `detail`, e.g. "$80.00 exceeds this app's $50 per-order safety cap" — not the
// old "POST /wallets/7/orders -> 400: {...}" noise) and (b) branch on `.status` (e.g. 401 → re-login)
// without string-parsing. Reusable everywhere API calls are made.
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly method: string;
  readonly path: string;
  constructor(status: number, detail: string, method: string, path: string) {
    super(detail || `Request failed (${status})`);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.method = method;
    this.path = path;
  }
}

// Pull FastAPI's `{"detail": "..."}` out of an error body; fall back to the raw text (trimmed) if it isn't
// that shape, so a message is always human-readable.
function extractDetail(raw: string): string {
  try {
    const j = JSON.parse(raw);
    if (j && typeof j.detail === 'string') return j.detail;
    if (j && Array.isArray(j.detail) && j.detail[0]?.msg) return String(j.detail[0].msg); // pydantic 422
  } catch {
    /* not JSON — use the raw text */
  }
  return raw.trim();
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    throw new ApiError(res.status, extractDetail(await res.text()), init?.method ?? 'GET', path);
  }
  return res.json() as Promise<T>;
}

function authHeader(token?: string): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function apiGet<T>(path: string, token?: string): Promise<T> {
  return request<T>(path, { headers: authHeader(token) });
}

export function apiPost<T>(path: string, body?: unknown, token?: string): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeader(token) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

export function apiPut<T>(path: string, body?: unknown, token?: string): Promise<T> {
  return request<T>(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeader(token) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

export function apiDelete<T>(path: string, token?: string): Promise<T> {
  return request<T>(path, { method: 'DELETE', headers: authHeader(token) });
}
