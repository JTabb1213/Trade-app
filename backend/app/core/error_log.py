"""error_log.py — the dashboard backend's central, append-only error journal. ONE JSONL line per
abnormal event, written the instant it's caught. Closely modeled on the trading bots' own proven
error_log.py (bots/*/shared/errors/error_log.py) -- same reasoning: the TIMELINE is the most valuable
debugging signal, so this is one flat file with structured columns, not a file per error type or a
scattered handful of plain `logging` calls that just print to stdout and rotate out of the systemd
journal, unstructured and unqueryable, before anyone reads them.

Shared across every backend process (aa-demo, aa-dashboard-backend, aa-portfolio-collector, ...) -- they
all write to the SAME file, since an incident is usually easier to understand interleaved by time than
split across N per-process files (same reasoning the bots' own version documents).

Two DELIBERATE exclusions -- what does NOT belong here:
  - Expected, user-actionable outcomes (bad input, insufficient funds, an IOC missing on slippage, below
    Hyperliquid's own order minimum, over your own trading-limits cap) are NOT logged here. Those already
    become a clean HTTPException(400, detail=...) straight to the user (routes/trade.py etc.) -- that's
    correct behavior, not a bug, and this journal is for what a human OPERATOR needs to know about, not
    what the end user already sees cleanly in the UI.
  - A caught exception only gets a full traceback when it's genuinely UNEXPECTED (no recognized category
    on it) -- an already-understood, typed failure ("could not reach Hyperliquid") doesn't need one; its
    message already says what happened. An untyped exception's very unfamiliarity IS the signal that a
    traceback is worth keeping.

Record columns:
  ts          ISO-8601 UTC timestamp
  severity    "warning" | "error" | "critical"
  category    "network" | "venue" | "account" | "data" | "system"
  event       short code for the operation that failed (place_order / alchemy_address_update / reconcile / ...)
  service     which process/daemon this came from ("dashboard-backend" | "portfolio-collector" |
              "price-collector" | "candle-collector") -- distinct from the Agent-level Datadog `service`
              tag (which covers the whole errors.jsonl file uniformly); this field is what a Datadog Log
              Pipeline "Service Remapper" reads to split them apart in the UI while keeping ONE
              interleaved file (see the module docstring reasoning for why one file beats several).
  route       the request path, if this happened inside a request ("/wallets/7/orders"), else null
  account_id  the logged-in account involved, or null
  address     the wallet/on-chain address involved, or null
  error_type  exception class name ("" for a condition log() with no exception)
  message     human-readable one-liner
  detail      small dict of extra context (status_code, response body, addresses attempted, ...)
  traceback   truncated traceback for UNEXPECTED exceptions; null otherwise

Two entry points, both fail-safe -- NEVER raise, since a lost log line must not break the thing it's
reporting on:
  record(exc, ...)  — from a caught exception. category/severity are read off the exception via duck
                      typing where present (works for any future typed error class without this module
                      needing to know about it), defaulting to category="system"/severity="error" (and a
                      captured traceback) for a plain, unrecognized exception.
  log(message, ...) — from a CONDITION with no exception object; category/severity passed explicitly.
"""
from __future__ import annotations

import json
import logging
import traceback as _tb
from datetime import datetime, timezone
from pathlib import Path

from app.core import config as cfg

_SEVERITIES = ("warning", "error", "critical")
_TRACEBACK_MAXLEN = 2000   # keep the TAIL -- that's where the actual raise is

_stdlib_log = logging.getLogger("error_log")


class ErrorLog:
    """Append-only error journal. A None path disables writing (tests that construct one directly with
    no file)."""

    def __init__(self, path: Path | None):
        self.path = path
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, exc: BaseException, *, service: str = "dashboard-backend", event: str | None = None,
              route: str | None = None, account_id: int | None = None, address: str | None = None,
              detail: dict | None = None, severity: str | None = None,
              category: str | None = None, include_traceback: bool | None = None) -> None:
        is_typed = hasattr(exc, "category")
        if include_traceback is None:
            include_traceback = not is_typed
        tb = None
        if include_traceback:
            try:
                tb = "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))[-_TRACEBACK_MAXLEN:]
            except Exception:
                tb = None
        merged = dict(getattr(exc, "detail", None) or {})
        if detail:
            merged.update(detail)
        self._write(
            severity=severity or getattr(exc, "severity", None) or "error",
            category=category or getattr(exc, "category", None) or "system",
            service=service, event=event, route=route, account_id=account_id, address=address,
            error_type=type(exc).__name__, message=str(exc), detail=merged, traceback=tb,
        )

    def log(self, message: str, *, service: str = "dashboard-backend", severity: str = "error",
           category: str = "system", event: str | None = None, route: str | None = None,
           account_id: int | None = None, address: str | None = None, detail: dict | None = None) -> None:
        self._write(severity=severity, category=category, service=service, event=event, route=route,
                   account_id=account_id, address=address, error_type="", message=message,
                   detail=detail or {}, traceback=None)

    def _write(self, **fields) -> None:
        """Assemble and append one record. NEVER raises."""
        try:
            sev = fields["severity"] if fields["severity"] in _SEVERITIES else "error"
            rec = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "severity": sev,
                "category": fields["category"],
                "service": fields["service"],
                "event": fields["event"],
                "route": fields["route"],
                "account_id": fields["account_id"],
                "address": fields["address"],
                "error_type": fields["error_type"],
                "message": fields["message"],
                "detail": fields["detail"] or {},
                "traceback": fields["traceback"],
            }
            if self.path is None:
                return
            with self.path.open("a") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except Exception as e:   # noqa: BLE001 — last resort: the logger itself failed, never raise
            _stdlib_log.warning("[error_log] FAILED to log (%s); continuing", e)


# One shared instance for the whole process — every module imports and calls record()/log() directly,
# the same plain-module-function style already used elsewhere in this app (activity_store, pending_transfers).
_log = ErrorLog(Path(cfg.ERROR_LOG_PATH) if cfg.ERROR_LOG_PATH else None)


def record(exc: BaseException, **kwargs) -> None:
    _log.record(exc, **kwargs)


def log(message: str, **kwargs) -> None:
    _log.log(message, **kwargs)
