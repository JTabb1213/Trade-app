"""routes/sub_accounts.py — the logged-in user's "books" (sub_accounts): list, create, delete. A book is
a P&L bucket that groups wallets and (later) subscribes to a strategy or trades manually -- see
ACCOUNTS_DESIGN.md. No keys live on a book; it's pure grouping (account -> sub_account -> wallet).
Session-gated like the rest (routes/deps.py)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routes.deps import get_current_account_id
from app.services.identity import sub_accounts as sub_accounts_service

router = APIRouter(prefix="/sub-accounts", tags=["sub-accounts"])


class NewSubAccount(BaseModel):
    name: str = Field(min_length=1)
    mode: str = Field(default="manual", pattern="^(manual|strategy|paper)$")


@router.get("")
def list_sub_accounts(account_id: int = Depends(get_current_account_id)) -> list[dict]:
    return sub_accounts_service.list_sub_accounts(account_id)


@router.post("")
def create_sub_account(body: NewSubAccount, account_id: int = Depends(get_current_account_id)) -> dict:
    try:
        return sub_accounts_service.create_sub_account(account_id, body.name, body.mode)
    except sub_accounts_service.SubAccountError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.delete("/{sub_account_id}")
def delete_sub_account(sub_account_id: int, account_id: int = Depends(get_current_account_id)) -> dict:
    """Delete an empty, non-Main book. 400 if it still holds wallets, is Main, or doesn't exist."""
    try:
        sub_accounts_service.delete_sub_account(account_id, sub_account_id)
    except sub_accounts_service.SubAccountError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}
