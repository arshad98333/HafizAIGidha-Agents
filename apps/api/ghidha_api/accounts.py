"""Web UI sign-in and role-based access control.

    GET  /auth/config          public: which sign-in methods the UI should offer
    POST /auth/entra           exchange a Microsoft Entra ID token for a session cookie
    POST /auth/dev             local only: sign in as any email (no Entra app needed)
    POST /auth/logout          clear the session
    GET  /auth/me              the signed-in user, roles and permissions
    GET  /admin/roles          role catalogue                        (users:admin)
    GET  /admin/users          everyone who signed in or was invited (users:admin)
    POST /admin/users          invite an email with roles            (users:admin)
    PUT  /admin/users/{email}  change roles, token limits, or disable  (users:admin)

Entra ID proves who the user is (work accounts, or Google accounts federated through Entra
External ID); this service decides what they may do. Roles live in the
role store (a JSON document in Blob Storage, keyless), never in the token, so a change
applies on the user's next request. Emails in GHIDHA_ADMIN_EMAILS are always Admin and
cannot be demoted or disabled from the UI, so the service can never lock its owner out.

Registration: with an Entra External ID authority people create their own account on Microsoft's
sign-up page; the first time a new email signs in it gets GHIDHA_SIGNUP_DEFAULT_ROLES (empty =
no access until an admin grants a role). Each account also carries optional token limits that
override the defaults (quotas.py).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Annotated, Any

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from ghidha_adapters.settings import Settings
from pydantic import BaseModel, Field

from .auth import ROLE_PERMISSIONS, SESSION_COOKIE, Principal, require, settings_dep
from .quotas import Limits, Quotas

log = logging.getLogger("ghidha.accounts")

ID_TOKEN_MAX_AGE_S = 600  # an ID token is exchanged right after sign-in, never replayed later
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ADMIN_ROLE = "Admin"
NOT_FOUND = ("KeyError", "ResourceNotFoundError")  # in-memory store, Azure Blob
REFRESH_S = 30.0  # how stale a replica's copy of the roles may get


def normalise_email(email: str) -> str:
    return email.strip().lower()


@dataclass
class Account:
    email: str
    name: str = ""
    picture: str = ""
    roles: list[str] = field(default_factory=list)
    disabled: bool = False
    created_at: float = field(default_factory=time.time)
    last_login_at: float | None = None
    updated_by: str | None = None
    token_limit_daily: int | None = None  # None = the default from settings; 0 = no model use
    token_limit_monthly: int | None = None
    self_registered: bool = False  # created by its own first sign-in, not by an invite


class AccountRejected(Exception):
    pass


class AccountStore:
    """Accounts and their roles. One JSON document in the `config` container, re-read before
    every write and at most REFRESH_S old on reads, so replicas converge.
    shortcut: two writes in the same instant on two replicas, last one wins; PostgreSQL in Phase 3."""

    CONTAINER = "config"
    NAME = "rbac/accounts.json"

    def __init__(self, objects: Any, admin_emails: set[str], signup_roles: list[str] | None = None) -> None:
        self.objects = objects
        self.admin_emails = {normalise_email(e) for e in admin_emails if e.strip()}
        self.signup_roles = sorted({r.strip() for r in signup_roles or [] if r.strip()})
        self._check_roles(self.signup_roles)  # a typo in configuration fails at start-up, loudly
        self.accounts: dict[str, Account] = {}
        self._lock = asyncio.Lock()
        self.loaded_at: float | None = None

    async def _read(self) -> dict[str, Account]:
        """The stored accounts; {} only when the file does not exist yet. Other errors raise,
        so an unreachable store is never mistaken for an empty one (and then overwritten)."""
        try:
            raw = json.loads(await self.objects.get(self.CONTAINER, self.NAME))
        except Exception as exc:
            if type(exc).__name__ in NOT_FOUND:
                return {}
            raise
        known = set(Account.__dataclass_fields__)
        return {
            a["email"]: Account(**{k: v for k, v in a.items() if k in known}) for a in raw.get("accounts", [])
        }

    async def _reload(self) -> None:
        self.accounts = await self._read()
        for email in self.admin_emails:
            self.accounts.setdefault(email, Account(email=email, updated_by="config"))
        self.loaded_at = time.monotonic()

    async def load(self) -> None:
        """Startup. Never fails the app: configured admins work even if storage is down."""
        try:
            await self._reload()
        except Exception as exc:
            log.warning("account_store_unreachable", extra={"reason": type(exc).__name__})
            self.accounts = {e: Account(email=e, updated_by="config") for e in self.admin_emails}

    async def refresh(self) -> None:
        """Pick up role changes made on other replicas; keep the current copy on errors."""
        if self.loaded_at is not None and time.monotonic() - self.loaded_at < REFRESH_S:
            return
        try:
            async with self._lock:
                await self._reload()
        except Exception as exc:
            log.warning("account_store_refresh_failed", extra={"reason": type(exc).__name__})

    async def _save(self) -> None:
        body = {"version": 1, "accounts": [asdict(a) for a in self.accounts.values()]}
        await self.objects.put(
            self.CONTAINER,
            self.NAME,
            json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8"),
            "application/json",
        )

    def is_config_admin(self, email: str) -> bool:
        return normalise_email(email) in self.admin_emails

    def get(self, email: str) -> Account | None:
        return self.accounts.get(normalise_email(email))

    def roles_for(self, email: str) -> list[str]:
        acct = self.get(email)
        roles = list(acct.roles) if acct else []
        if self.is_config_admin(email) and ADMIN_ROLE not in roles:
            roles.insert(0, ADMIN_ROLE)
        return roles

    def limits_for(self, email: str, settings: Settings) -> Limits:
        acct = self.get(email)
        daily = acct.token_limit_daily if acct and acct.token_limit_daily is not None else None
        monthly = acct.token_limit_monthly if acct and acct.token_limit_monthly is not None else None
        return Limits(
            daily=settings.token_limit_daily if daily is None else daily,
            monthly=settings.token_limit_monthly if monthly is None else monthly,
        )

    def view(self, acct: Account) -> dict[str, Any]:
        return {
            **asdict(acct),
            "roles": self.roles_for(acct.email),
            "config_admin": self.is_config_admin(acct.email),
        }

    async def record_login(self, email: str, name: str, picture: str) -> Account:
        email = normalise_email(email)
        async with self._lock:
            await self._reload()
            acct = self.accounts.get(email)
            if acct is None:  # first sign-in of an account nobody invited: self-registration
                acct = Account(
                    email=email, roles=list(self.signup_roles), self_registered=True, updated_by="sign-up"
                )
            if acct.disabled:
                raise AccountRejected("account disabled")
            acct.name = name or acct.name
            acct.picture = picture or acct.picture
            acct.last_login_at = time.time()
            self.accounts[email] = acct
            await self._save()
            return acct

    async def invite(self, email: str, roles: list[str], by: str) -> Account:
        email = normalise_email(email)
        self._check_roles(roles)
        async with self._lock:
            await self._reload()
            if email in self.accounts:
                raise AccountRejected("account already exists")
            acct = Account(email=email, roles=sorted(set(roles)), updated_by=by)
            self.accounts[email] = acct
            await self._save()
            return acct

    async def update(
        self,
        email: str,
        by: str,
        roles: list[str] | None,
        disabled: bool | None,
        limits: dict[str, int | None] | None = None,
    ) -> Account:
        email = normalise_email(email)
        async with self._lock:
            await self._reload()
            acct = self.accounts.get(email)
            if acct is None:
                raise KeyError(email)
            if roles is not None:
                self._check_roles(roles)
                if self.is_config_admin(email) and ADMIN_ROLE not in roles:
                    raise AccountRejected("this admin is set in configuration (GHIDHA_ADMIN_EMAILS)")
                if (
                    email == normalise_email(by)
                    and ADMIN_ROLE in self.roles_for(email)
                    and ADMIN_ROLE not in roles
                ):
                    raise AccountRejected("you cannot remove your own Admin role")
                acct.roles = sorted(set(roles))
            if disabled is not None:
                if disabled and (self.is_config_admin(email) or email == normalise_email(by)):
                    raise AccountRejected("this account cannot be disabled here")
                acct.disabled = disabled
            for name, value in (limits or {}).items():
                if name not in ("token_limit_daily", "token_limit_monthly"):
                    raise AccountRejected(f"unknown limit: {name}")
                if value is not None and value < 0:
                    raise AccountRejected("a token limit cannot be negative")
                setattr(acct, name, value)
            acct.updated_by = by
            await self._save()
            return acct

    @staticmethod
    def _check_roles(roles: list[str]) -> None:
        unknown = sorted(set(roles) - set(ROLE_PERMISSIONS))
        if unknown:
            raise AccountRejected(f"unknown roles: {', '.join(unknown)}")


# --- tokens -------------------------------------------------------------------------------


@dataclass(frozen=True)
class OidcProvider:
    issuer: str
    jwks: Any  # anything with get_signing_key_from_jwt(token) -> key with .key


@lru_cache(maxsize=4)
def discover(authority: str) -> OidcProvider:
    """The tenant's issuer and signing keys from its OpenID configuration. Single tenant only:
    a multi-tenant authority (common, organizations) would accept any Entra tenant's users."""
    url = authority.rstrip("/") + "/.well-known/openid-configuration"
    meta = httpx.get(url, timeout=10).raise_for_status().json()
    if "{tenantid}" in meta["issuer"]:
        raise RuntimeError("GHIDHA_ENTRA_AUTHORITY must name one tenant, not common/organizations")
    return OidcProvider(issuer=meta["issuer"], jwks=jwt.PyJWKClient(meta["jwks_uri"], cache_keys=True))


def verify_entra_id_token(token: str, client_id: str, provider: OidcProvider) -> dict[str, Any]:
    """Signature (the tenant's published keys), audience (our SPA client ID), the tenant's exact
    issuer, expiry, a fresh issue time and an email. Raises jwt.PyJWTError on any failure."""
    key = provider.jwks.get_signing_key_from_jwt(token)
    claims: dict[str, Any] = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        audience=client_id,
        issuer=provider.issuer,
        options={"require": ["exp", "iat", "iss", "sub", "aud"]},
        leeway=30,
    )
    if time.time() - float(claims["iat"]) > ID_TOKEN_MAX_AGE_S:
        raise jwt.InvalidTokenError("ID token too old")
    # External ID returns `email` (verified by an email code, or by Google when federated);
    # workforce tenants return the sign-in name in `preferred_username`.
    email = claims.get("email") or claims.get("preferred_username") or ""
    if not EMAIL_RE.match(str(email)):
        raise jwt.InvalidTokenError("no email in the token")
    claims["email"] = str(email)
    return claims


def issue_session(email: str, secret: str, ttl_minutes: int, method: str) -> str:
    now = int(time.time())
    claims = {"sub": email, "iat": now, "exp": now + ttl_minutes * 60, "typ": "session", "amr": method}
    return jwt.encode(claims, secret, algorithm="HS256")


SESSION_KEY = "rbac/session.key"


async def load_session_key(objects: Any, configured: str) -> str:
    """The cookie-signing key: generated once, kept in Blob Storage (keyless, no secret in the
    template) and shared by every replica. shortcut: two replicas starting for the very first time
    at the same moment may each write one; sessions then break until the next restart."""
    if configured:
        return configured
    try:
        stored: bytes = await objects.get(AccountStore.CONTAINER, SESSION_KEY)
        return stored.decode()
    except Exception as exc:
        if type(exc).__name__ not in NOT_FOUND:  # storage down: sign-ins still work on this replica
            log.warning("session_key_unreachable", extra={"reason": type(exc).__name__})
            return secrets.token_urlsafe(48)
    key = secrets.token_urlsafe(48)
    await objects.put(AccountStore.CONTAINER, SESSION_KEY, key.encode(), "text/plain")
    return key


def session_secret(request: Request, settings: Settings) -> str:
    key: str = request.app.state.session_key
    return key


# --- routes -------------------------------------------------------------------------------


class EntraSignIn(BaseModel):
    id_token: str = Field(min_length=20, max_length=16000)


class DevSignIn(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(default="", max_length=120)


class Invite(BaseModel):
    email: str = Field(max_length=254)
    roles: list[str] = Field(default_factory=list, max_length=10)


class AccountUpdate(BaseModel):
    roles: list[str] | None = Field(default=None, max_length=10)
    disabled: bool | None = None
    # Send null to go back to the default; leave the field out to keep the current value.
    token_limit_daily: int | None = Field(default=None, ge=0, le=1_000_000_000)
    token_limit_monthly: int | None = Field(default=None, ge=0, le=10_000_000_000)


def store_of(request: Request) -> AccountStore:
    store: AccountStore = request.app.state.accounts
    return store


def _me(store: AccountStore, acct: Account, method: str, settings: Settings) -> dict[str, Any]:
    roles = store.roles_for(acct.email)
    perms = sorted(
        Principal(subject=acct.email, tenant_id=settings.default_tenant_id, roles=roles).permissions
    )
    return {
        "email": acct.email,
        "name": acct.name,
        "picture": acct.picture,
        "roles": roles,
        "permissions": perms,
        "tenant_id": settings.default_tenant_id,
        "method": method,
    }


def _set_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.env != "local",
        samesite="lax",
        path="/",
    )


# Module level on purpose: FastAPI cannot resolve Annotated aliases defined inside a function
# under `from __future__ import annotations` (lessons log, 2026-12-21).
SettingsDep = Annotated[Settings, Depends(settings_dep)]
Admin = Annotated[Principal, Depends(require("users:admin"))]


def build_router() -> APIRouter:
    router = APIRouter()

    @router.get("/auth/config")
    async def auth_config(settings: SettingsDep) -> dict[str, Any]:
        entra = settings.entra_spa_client_id and settings.entra_authority
        return {
            "entra": {"client_id": settings.entra_spa_client_id, "authority": settings.entra_authority}
            if entra
            else None,
            "dev_sign_in": settings.env == "local",
            # Self sign-up exists only on Entra External ID (ciamlogin.com) authorities.
            "sign_up": bool(entra) and ".ciamlogin.com" in settings.entra_authority.lower(),
        }

    async def _sign_in(
        request: Request,
        response: Response,
        settings: Settings,
        email: str,
        name: str,
        picture: str,
        method: str,
    ) -> dict[str, Any]:
        store = store_of(request)
        try:
            acct = await store.record_login(email, name, picture)
        except AccountRejected as exc:
            raise HTTPException(403, str(exc)) from exc
        token = issue_session(
            acct.email, session_secret(request, settings), settings.session_ttl_minutes, method
        )
        _set_cookie(response, token, settings)
        log.info("sign_in", extra={"method": method, "roles": ",".join(store.roles_for(acct.email))})
        return _me(store, acct, method, settings)

    @router.post("/auth/entra")
    async def entra_sign_in(
        body: EntraSignIn, request: Request, response: Response, settings: SettingsDep
    ) -> dict[str, Any]:
        if not (settings.entra_spa_client_id and settings.entra_authority):
            raise HTTPException(404, "Entra ID sign-in is not configured")
        try:
            provider = getattr(request.app.state, "entra_oidc", None) or await asyncio.to_thread(
                discover, settings.entra_authority
            )
            claims = await asyncio.to_thread(
                verify_entra_id_token, body.id_token, settings.entra_spa_client_id, provider
            )
        except jwt.PyJWTError as exc:
            raise HTTPException(401, "Entra ID sign-in could not be verified") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Entra ID is unreachable") from exc
        return await _sign_in(
            request, response, settings, claims["email"], str(claims.get("name", "")), "", "entra"
        )

    @router.post("/auth/dev")
    async def dev_sign_in(
        body: DevSignIn, request: Request, response: Response, settings: SettingsDep
    ) -> dict[str, Any]:
        if settings.env != "local":
            raise HTTPException(404, "not found")
        if not EMAIL_RE.match(body.email.strip()):
            raise HTTPException(422, "enter a valid email address")
        return await _sign_in(request, response, settings, body.email, body.name, "", "dev")

    @router.post("/auth/logout", status_code=204)
    async def logout(response: Response, settings: SettingsDep) -> None:
        response.delete_cookie(
            SESSION_COOKIE, path="/", secure=settings.env != "local", httponly=True, samesite="lax"
        )

    @router.get("/auth/me")
    async def me(request: Request, settings: SettingsDep) -> dict[str, Any]:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            raise HTTPException(401, "not signed in")
        try:
            claims = jwt.decode(token, session_secret(request, settings), algorithms=["HS256"])
        except jwt.PyJWTError as exc:
            raise HTTPException(401, "session expired") from exc
        store = store_of(request)
        await store.refresh()
        acct = store.get(claims["sub"])
        if acct is None or acct.disabled:
            raise HTTPException(401, "account disabled")
        return _me(store, acct, str(claims.get("amr", "")), settings)

    @router.get("/admin/roles")
    async def roles(_: Admin) -> list[dict[str, Any]]:
        return [{"id": r, "permissions": sorted(p)} for r, p in ROLE_PERMISSIONS.items()]

    async def _admin_view(request: Request, settings: Settings, acct: Account) -> dict[str, Any]:
        store = store_of(request)
        quotas: Quotas = request.app.state.quotas
        limits = store.limits_for(acct.email, settings)
        return {
            **store.view(acct),
            "limits": {"daily": limits.daily, "monthly": limits.monthly},
            "default_limits": {"daily": settings.token_limit_daily, "monthly": settings.token_limit_monthly},
            "usage": await quotas.usage(acct.email, limits),
        }

    @router.get("/admin/users")
    async def users(request: Request, settings: SettingsDep, _: Admin) -> list[dict[str, Any]]:
        store = store_of(request)
        await store.refresh()
        return [
            await _admin_view(request, settings, a)
            for a in sorted(store.accounts.values(), key=lambda a: a.email)
        ]

    @router.post("/admin/users", status_code=201)
    async def invite(body: Invite, request: Request, settings: SettingsDep, admin: Admin) -> dict[str, Any]:
        if not EMAIL_RE.match(body.email.strip()):
            raise HTTPException(422, "enter a valid email address")
        store = store_of(request)
        try:
            acct = await store.invite(body.email, body.roles, admin.subject)
        except AccountRejected as exc:
            raise HTTPException(409, str(exc)) from exc
        return await _admin_view(request, settings, acct)

    @router.put("/admin/users/{email}")
    async def update(
        email: str, body: AccountUpdate, request: Request, settings: SettingsDep, admin: Admin
    ) -> dict[str, Any]:
        store = store_of(request)
        fields = ("token_limit_daily", "token_limit_monthly")
        limits: dict[str, int | None] = {k: getattr(body, k) for k in fields if k in body.model_fields_set}
        try:
            acct = await store.update(email, admin.subject, body.roles, body.disabled, limits)
        except KeyError as exc:
            raise HTTPException(404, "account not found") from exc
        except AccountRejected as exc:
            raise HTTPException(409, str(exc)) from exc
        return await _admin_view(request, settings, acct)

    return router
