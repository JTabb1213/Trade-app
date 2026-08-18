"""routes/hyperliquid.py — HTTP layer only: parse the request, call the service, return the result.
All routes here are HL-domain (accounts/fills/state); SQL-backed or EVM-wallet routes get their own
file when they exist, not added here."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.models.fills import Fill
from app.services.hyperliquid import service as hl_service

router = APIRouter(prefix="/accounts", tags=["hyperliquid"])


@router.get("")
def list_accounts() -> list[str]:
    return hl_service.list_accounts()


@router.get("/{account}/fills", response_model=list[Fill])
def get_fills(account: str, limit: Optional[int] = Query(None, gt=0, le=2000)):
    try:
        return hl_service.get_fills(account, limit)
    except hl_service.UnknownAccountError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{account}/state")
def get_account_state(account: str):
    try:
        return hl_service.get_account_state(account)
    except hl_service.UnknownAccountError as e:
        raise HTTPException(status_code=404, detail=str(e))
