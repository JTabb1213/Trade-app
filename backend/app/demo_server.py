"""demo_server.py — TEMPORARY public-demo wrapper. Imports the real app (app.server) and additionally serves
the BUILT frontend (../../frontend_dist) as static files at '/', so the SPA and the API are same-origin on a
single port. Meant to run on a PRIVATE port (127.0.0.1:8001) behind Caddy for a short-lived public demo — it
is NOT the production service (that's aa-dashboard-backend on :8000, untouched). Tear down by stopping this
process (systemctl stop aa-demo). It adds NO new capability: every money action stays exactly as
session-/owner-key-gated as in app.server; this only bolts the static SPA onto the same origin."""
from __future__ import annotations

from pathlib import Path

from fastapi.staticfiles import StaticFiles

from app.server import app

# repo-root/frontend_dist  (this file is repo-root/backend/app/demo_server.py)
_DIST = Path(__file__).resolve().parents[2] / "frontend_dist"

# Mounted LAST — after every API router is already registered in app.server — so the API routes still win and
# only unmatched paths fall through to the SPA. html=True serves index.html at '/'.
app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="spa")
