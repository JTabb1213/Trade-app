"""routes/deps.py — shared FastAPI dependency for the self-service accounts subsystem: pulls the
bearer token off `Authorization: Bearer <token>` and resolves it to an account_id via auth.py's
session table. Shared by routes/auth.py (logout) and routes/wallets.py (every route)."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException

from app.services.identity import auth as auth_service


def get_current_token(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing Authorization: Bearer <token> header")
    return authorization.removeprefix("Bearer ").strip()


def get_current_account_id(token: str = Depends(get_current_token)) -> int:
    account_id = auth_service.resolve_session(token)
    if account_id is None:
        raise HTTPException(status_code=401, detail="invalid or expired session")
    return account_id
