"""Who is calling and what they may do (FastAPI dependency).

Three ways in, checked in this order:
  1. the web UI's session cookie (Entra ID sign-in, see accounts.py); roles from the role store
  2. local development headers when GHIDHA_AUTH_DISABLED (refused in staging/prod)
  3. an Entra ID bearer token with app roles (service-to-service and API clients)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from ghidha_adapters.settings import Settings, get_settings

# App roles (Entra app registration) -> permissions from the build plan.
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "QA.Officer": {"ask", "case:own", "case:approve"},
    "QA.Senior": {"ask", "case:own", "case:approve", "case:signoff"},
    "Importer": {"ask", "case:own"},
    "Trainer": {"simulate"},
    "Corpus.Admin": {"corpus:admin"},
    "Platform.Engineer": {"ops:read", "ops:deploy"},
}
# Admin: every permission above plus managing who has which role.
ROLE_PERMISSIONS["Admin"] = set().union(*ROLE_PERMISSIONS.values()) | {"users:admin"}

SESSION_COOKIE = "ghidha_session"
CSRF_HEADER = "x-ghidha-csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class Principal:
    subject: str
    tenant_id: str
    roles: list[str] = field(default_factory=list)

    @property
    def permissions(self) -> set[str]:
        out: set[str] = set()
        for r in self.roles:
            out |= ROLE_PERMISSIONS.get(r, set())
        return out


@lru_cache
def _jwks(tenant: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"https://login.microsoftonline.com/{tenant}/discovery/v2.0/keys")


def settings_dep() -> Settings:
    return get_settings()


async def _session_principal(request: Request, token: str, settings: Settings) -> Principal:
    from .accounts import session_secret, store_of

    try:
        claims = jwt.decode(token, session_secret(request, settings), algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired") from exc
    store = store_of(request)
    await store.refresh()
    acct = store.get(claims["sub"])
    if acct is None or acct.disabled:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "account disabled")
    # Cookies ride along on cross-site requests; a custom header cannot (no CORS here).
    if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "missing CSRF header")
    return Principal(
        subject=acct.email, tenant_id=settings.default_tenant_id, roles=store.roles_for(acct.email)
    )


async def current_principal(
    request: Request, settings: Annotated[Settings, Depends(settings_dep)]
) -> Principal:
    session = request.cookies.get(SESSION_COOKIE)
    if session and getattr(request.app.state, "accounts", None) is not None:
        return await _session_principal(request, session, settings)
    if settings.auth_disabled:
        # Local/dev only (refused in staging/prod by get_settings). Headers let tests and
        # local runs act as different users, roles and tenants.
        roles = request.headers.get("x-dev-roles", "QA.Officer,Platform.Engineer")
        return Principal(
            subject=request.headers.get("x-dev-user", "local-dev"),
            tenant_id=request.headers.get("x-dev-tenant", "local"),
            roles=[r.strip() for r in roles.split(",") if r.strip()],
        )
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    token = header.split(" ", 1)[1]
    try:
        key = _jwks(settings.entra_tenant_id).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=settings.entra_api_audience,
            issuer=f"https://login.microsoftonline.com/{settings.entra_tenant_id}/v2.0",
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from exc
    return Principal(
        subject=claims["sub"], tenant_id=claims.get("tid", ""), roles=list(claims.get("roles", []))
    )


def require(permission: str):  # type: ignore[no-untyped-def]
    def check(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if permission not in principal.permissions:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"needs {permission}")
        return principal

    return check
