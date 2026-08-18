"""routes/auth.py — signup/login/logout for the self-service accounts subsystem. Thin HTTP layer over
services/identity/auth.py; see that module's docstring for the password-hashing/session design."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.ratelimit import rate_limit
from app.routes.deps import get_current_token
from app.services.identity import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

# Public + internet-reachable (aa-demo). login is the sensitive one: each attempt is a ~100ms PBKDF2, so
# it's both a credential-stuffing and a CPU-DoS target. signup is capped hard (account creation is rare);
# prelogin is looser (a login does one, and it's cheap). (per_ip, overall) = (max_hits, per_seconds).
_login_limit = rate_limit("login", per_ip=(5, 60), overall=(60, 60))
_signup_limit = rate_limit("signup", per_ip=(3, 3600), overall=(30, 3600))
_prelogin_limit = rate_limit("prelogin", per_ip=(20, 60), overall=(200, 60))


class PreloginBody(BaseModel):
    # Deliberately as permissive as LoginBody (not SignupBody's charset/length rule): an account created
    # before that rule existed must still be able to prelogin/log in under whatever name it has.
    username: str = Field(min_length=1)


class SignupBody(BaseModel):
    # Charset + length restriction applies to NEW accounts only -- see identity/auth.py's signup() for the
    # matching case-insensitive-uniqueness + lowercase-storage half of this fix (L3).
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    auth_hash: str = Field(min_length=1)      # client-derived; the raw password never leaves the browser
    kdf_salt: str = Field(min_length=1)
    kdf_iterations: int = Field(gt=0)


class LoginBody(BaseModel):
    username: str = Field(min_length=1)
    auth_hash: str = Field(min_length=1)


@router.post("/prelogin", dependencies=[Depends(_prelogin_limit)])
def prelogin(body: PreloginBody) -> dict:
    """Return the KDF salt + iterations for a username so the browser can derive its vault key + auth hash
    before /login. Public (no auth) and does not reveal whether the account exists."""
    return auth_service.prelogin(body.username)


@router.post("/signup", dependencies=[Depends(_signup_limit)])
def signup(body: SignupBody) -> dict:
    try:
        token, canonical_username = auth_service.signup(
            body.username, body.auth_hash, body.kdf_salt, body.kdf_iterations
        )
    except auth_service.AuthError as e:
        raise HTTPException(status_code=409, detail=str(e))
    # canonical_username, not body.username: signup() may have normalized casing (L3) -- return what was
    # actually stored so the client's local caches key off the real account name, not the raw input.
    return {"token": token, "username": canonical_username}


@router.post("/login", dependencies=[Depends(_login_limit)])
def login(body: LoginBody) -> dict:
    try:
        token = auth_service.login(body.username, body.auth_hash)
    except auth_service.AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    return {"token": token, "username": body.username}


@router.post("/logout")
def logout(token: str = Depends(get_current_token)) -> dict:
    auth_service.logout(token)
    return {"ok": True}
