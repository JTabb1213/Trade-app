"""routes/vault.py — cross-device vault sync: the logged-in account's ENCRYPTED vault items (owner keys /
secret phrase as ciphertext the server can't read, plus a plaintext phrase-index). The browser pulls these
on login (so a new device doesn't re-import) and pushes changes as they happen. Session-gated; everything is
scoped to the caller's own account. See services/identity/vault.py — the server never holds a vault key."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routes.deps import get_current_account_id
from app.services.identity import vault as vault_service

router = APIRouter(prefix="/vault", tags=["vault"])


class Item(BaseModel):
    name: str = Field(min_length=1, max_length=128)   # 'key:<address>' | 'phrase' | 'phrase_index'
    value: str = Field(min_length=1, max_length=20000)  # encrypted blob JSON (or a small plaintext number)


class ItemName(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class SyncToggle(BaseModel):
    enabled: bool


@router.get("/sync")
def get_sync(account_id: int = Depends(get_current_account_id)) -> dict:
    """Whether cloud sync (encrypted key backup) is on for this account."""
    return {"enabled": vault_service.get_sync_enabled(account_id)}


@router.post("/sync")
def set_sync(body: SyncToggle, account_id: int = Depends(get_current_account_id)) -> dict:
    """Turn cloud sync on/off. Off also purges the server-side ciphertext (local vault untouched)."""
    vault_service.set_sync_enabled(account_id, body.enabled)
    return {"ok": True, "enabled": body.enabled}


@router.get("")
def list_vault(account_id: int = Depends(get_current_account_id)) -> list[dict]:
    """All encrypted vault items for this account (empty list if sync is disabled)."""
    return vault_service.list_items(account_id)


@router.post("")
def upsert_vault(body: Item, account_id: int = Depends(get_current_account_id)) -> dict:
    """Store/replace one encrypted item. No-op if sync is disabled. 400 if this account is at its vault
    item cap and `name` isn't already one of its items (the frontend sync hook treats this as best-effort
    and swallows it -- the local browser vault, the real key storage, is unaffected either way)."""
    try:
        vault_service.upsert_item(account_id, body.name, body.value)
    except vault_service.VaultError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}


@router.post("/delete")
def delete_vault(body: ItemName, account_id: int = Depends(get_current_account_id)) -> dict:
    """Remove one item (e.g. when a wallet is removed)."""
    vault_service.delete_item(account_id, body.name)
    return {"ok": True}
