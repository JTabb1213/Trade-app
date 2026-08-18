"""ratelimit.py — a tiny, dependency-free fixed-window rate limiter for the PUBLIC endpoints
(auth + lookup). This backend used to be tunnel-only; since aa-demo went public at euitrades.xyz,
/auth/login is internet-reachable and each attempt costs ~100ms of PBKDF2 CPU, so an unthrottled
caller can both credential-stuff accounts and pin the 2-vCPU VM.

Why hand-rolled instead of slowapi: no new dependency to install on the VM (a missing pip package
would fail the whole backend's startup — an outage), it works the instant it deploys, and we control
client-IP extraction behind Caddy (X-Forwarded-For). State is per-process in-memory: with two web
processes an attacker gets at most 2x a limit, which is fine for a throttle whose job is to blunt
brute-force + CPU-pinning, not to be a hard cryptographic boundary.

Each bucket enforces TWO independent windows:
  - PER-IP: stops one client hammering a single account's login.
  - GLOBAL: stops an attacker rotating spoofed X-Forwarded-For values (which defeats the per-IP key)
    from pinning the CPU — the aggregate cap catches what the per-IP key can't.
"""
from __future__ import annotations

import threading
import time

from fastapi import HTTPException, Request


class _Window:
    """A fixed-window counter: at most `limit` hits per `period` seconds for a given key, the count
    resetting when the window rolls over. Thread-safe (uvicorn serves requests from a threadpool)."""

    __slots__ = ("limit", "period", "_hits", "_lock")

    def __init__(self, limit: int, period: float) -> None:
        self.limit = limit
        self.period = period
        self._hits: dict[str, tuple[int, float]] = {}   # key -> (count_in_window, window_start_epoch)
        self._lock = threading.Lock()

    def allow(self, key: str, now: float) -> bool:
        with self._lock:
            count, start = self._hits.get(key, (0, now))
            if now - start >= self.period:      # window expired -> start a fresh one
                count, start = 0, now
            if count >= self.limit:
                return False
            self._hits[key] = (count + 1, start)
            return True

    def sweep(self, now: float) -> None:
        """Drop expired keys so the dict can't grow without bound under an IP-rotation attack."""
        with self._lock:
            for k in [k for k, (_, start) in self._hits.items() if now - start >= self.period]:
                del self._hits[k]


def client_ip(request: Request) -> str:
    """The real caller's IP. Behind Caddy, request.client.host is Caddy (127.0.0.1); the actual client
    is the FIRST entry of X-Forwarded-For, which Caddy sets. On the SSH-tunnel path there's no proxy and
    no untrusted XFF, so falling back to request.client.host there is correct."""
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


_GLOBAL_KEY = "*"


def rate_limit(bucket: str, *, per_ip: tuple[int, float], overall: tuple[int, float]):
    """Build a FastAPI dependency that 429s once EITHER the per-IP or the overall window is exceeded.
    `per_ip`/`overall` are (max_hits, per_seconds). Each call to this factory owns its own counters, so
    buckets are independent. Usage: `@router.post(..., dependencies=[Depends(rate_limit(...))])`."""
    ip_win = _Window(*per_ip)
    overall_win = _Window(*overall)
    last_sweep = [0.0]

    def dep(request: Request) -> None:
        now = time.time()
        if now - last_sweep[0] > 300:            # periodic cleanup, cheap
            ip_win.sweep(now)
            overall_win.sweep(now)
            last_sweep[0] = now
        if not overall_win.allow(_GLOBAL_KEY, now):
            raise HTTPException(status_code=429, detail="the service is busy — please try again shortly")
        if not ip_win.allow(client_ip(request), now):
            raise HTTPException(status_code=429,
                                detail="too many attempts — wait a minute and try again")

    return dep
