"""store.py — the tiny PriceStore seam. The price collector (collector.py) WRITES the latest HL mids here;
the /prices route READS them. Both sides only ever touch set_mids/get_mids, so WHERE the data physically
lives — a process-local dict, local Redis on the VM, or a remote Upstash — is a ONE-LINE swap in make_store(),
decided by the PRICE_REDIS_URL env var, with zero changes to the collector or the route.

In-memory only works when the writer and reader are the SAME process. A standalone collector (our case) is a
separate process from the backend, so they can't share plain memory — Redis is the shared store that bridges
them. Same code moves to Upstash (collector + backend on different VMs) by just changing the URL.
"""
from __future__ import annotations

import json
import os
import time


class PriceStore:
    def set_mids(self, mids: dict[str, str], ts: float | None = None) -> None:
        raise NotImplementedError

    def get_mids(self) -> tuple[dict[str, str], float]:
        """(mids, updated_at_epoch). Empty dict + 0.0 when nothing has been stored yet."""
        raise NotImplementedError


class MemoryPriceStore(PriceStore):
    """Process-local dict. Only useful when the collector and reader share one process (they don't here) —
    kept as the zero-dependency fallback + for tests."""

    def __init__(self) -> None:
        self._mids: dict[str, str] = {}
        self._ts = 0.0

    def set_mids(self, mids: dict[str, str], ts: float | None = None) -> None:
        self._mids = dict(mids)
        self._ts = ts if ts is not None else time.time()

    def get_mids(self) -> tuple[dict[str, str], float]:
        return self._mids, self._ts


class RedisPriceStore(PriceStore):
    """The whole snapshot as one JSON blob under a single key. Works across processes/machines: local Redis
    today, Upstash by just changing the URL. decode_responses so we read str, not bytes."""

    _KEY = "prices:allmids"

    def __init__(self, url: str) -> None:
        import redis  # local import so the dependency is only needed when Redis is actually used
        self._r = redis.Redis.from_url(url, decode_responses=True, socket_timeout=5)

    def set_mids(self, mids: dict[str, str], ts: float | None = None) -> None:
        blob = json.dumps({"updated_at": ts if ts is not None else time.time(), "mids": mids})
        self._r.set(self._KEY, blob)

    def get_mids(self) -> tuple[dict[str, str], float]:
        raw = self._r.get(self._KEY)
        if not raw:
            return {}, 0.0
        d = json.loads(raw)
        return d.get("mids", {}), float(d.get("updated_at", 0.0))


def make_store() -> PriceStore:
    """RedisPriceStore when PRICE_REDIS_URL is set (production: local Redis / later Upstash), else the
    in-memory fallback. THIS is the swap point — change the env var, not the code."""
    url = os.environ.get("PRICE_REDIS_URL")
    return RedisPriceStore(url) if url else MemoryPriceStore()
