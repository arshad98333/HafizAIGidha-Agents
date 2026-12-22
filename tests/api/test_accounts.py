"""Web UI sign-in (Microsoft Entra ID tokens), session cookie, CSRF and role-based access control."""

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

CLIENT_ID = "11111111-2222-3333-4444-555555555555"
TENANT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
AUTHORITY = f"https://arshadify.ciamlogin.com/{TENANT}/v2.0"
ISSUER = f"https://{TENANT}.ciamlogin.com/{TENANT}/v2.0"
ADMIN = "arshad@arshadify.online"
CSRF = {"x-ghidha-csrf": "1"}

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    """Stands in for the tenant's published signing keys."""

    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=_KEY.public_key())


def entra_token(email, *, aud=CLIENT_ID, iss=ISSUER, key=_KEY, name="A User", age=0, claim="email"):
    now = int(time.time()) - age
    claims = {
        "iss": iss,
        "aud": aud,
        "sub": f"s-{email}",
        "oid": f"o-{email}",
        "tid": TENANT,
        "name": name,
        "iat": now,
        "nbf": now,
        "exp": now + 3600,
    }
    if email:
        claims[claim] = email
    return jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GHIDHA_AUTH_DISABLED", "false")
    monkeypatch.setenv("GHIDHA_ENTRA_SPA_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GHIDHA_ENTRA_AUTHORITY", AUTHORITY)
    monkeypatch.setenv("GHIDHA_ADMIN_EMAILS", ADMIN)
    from ghidha_api.accounts import OidcProvider
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        c.app.state.entra_oidc = OidcProvider(issuer=ISSUER, jwks=FakeJwks())
        yield c


def sign_in(c, email, **kw):
    return c.post("/auth/entra", json={"id_token": entra_token(email, **kw)})


def test_auth_config_is_public_and_names_the_entra_app(client):
    cfg = client.get("/auth/config").json()
    assert cfg == {
        "entra": {"client_id": CLIENT_ID, "authority": AUTHORITY},
        "dev_sign_in": True,
        "sign_up": True,  # an External ID (ciamlogin.com) authority offers self sign-up
    }


def test_sign_in_is_off_without_an_entra_app(monkeypatch):
    monkeypatch.setenv("GHIDHA_ENTRA_SPA_CLIENT_ID", "")
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        assert c.get("/auth/config").json()["entra"] is None
        assert c.post("/auth/entra", json={"id_token": entra_token(ADMIN)}).status_code == 404


def test_configured_admin_signs_in_with_entra_and_gets_every_permission(client):
    r = sign_in(client, "Arshad@Arshadify.online", name="Arshad")
    assert r.status_code == 200
    me = client.get("/auth/me").json()
    assert me["email"] == ADMIN and me["name"] == "Arshad" and me["method"] == "entra"
    assert me["roles"] == ["Admin"]
    assert {"users:admin", "ask", "case:signoff", "ops:read", "simulate"} <= set(me["permissions"])
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_workforce_tokens_use_preferred_username(client):
    assert sign_in(client, "officer@arshadify.online", claim="preferred_username").status_code == 200
    assert client.get("/auth/me").json()["email"] == "officer@arshadify.online"


@pytest.mark.parametrize(
    "kw",
    [
        {"aud": "someone-elses-app"},
        {"iss": "https://login.microsoftonline.com/another-tenant/v2.0"},
        {"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)},
        {"age": 3600 - 60},  # still unexpired, but issued long ago: a replayed token
        {"age": 7200},  # expired
    ],
    ids=["wrong-audience", "other-tenant", "wrong-signature", "stale", "expired"],
)
def test_bad_entra_tokens_are_refused(client, kw):
    assert sign_in(client, ADMIN, **kw).status_code == 401
    assert client.get("/auth/me").status_code == 401


def test_token_without_an_email_is_refused(client):
    assert sign_in(client, "").status_code == 401
    assert sign_in(client, "not-an-email", claim="preferred_username").status_code == 401


def test_security_headers_allow_only_the_entra_origin(client, monkeypatch, tmp_path):
    from ghidha_api.main import web_headers

    csp = web_headers(AUTHORITY)["Content-Security-Policy"]
    assert "connect-src 'self' https://arshadify.ciamlogin.com" in csp
    assert "google" not in csp and "frame-ancestors 'none'" in csp
    assert "connect-src 'self';" in web_headers("")["Content-Security-Policy"]


def test_new_user_has_no_access_until_an_admin_grants_a_role(client):
    sign_in(client, "officer@example.com")
    assert client.get("/auth/me").json()["roles"] == []
    assert (
        client.post("/ask", json={"question": "Import documents for Oman?"}, headers=CSRF).status_code == 403
    )

    admin = TestClient(client.app)
    sign_in(admin, ADMIN)
    r = admin.put("/admin/users/officer@example.com", json={"roles": ["QA.Officer"]}, headers=CSRF)
    assert r.status_code == 200 and r.json()["roles"] == ["QA.Officer"]

    # the change applies on the next request: roles are read from the store, not the cookie
    assert (
        client.post("/ask", json={"question": "Import documents for Oman?"}, headers=CSRF).status_code == 200
    )
    assert client.get("/admin/users").status_code == 403


def test_cookie_requests_that_change_state_need_the_csrf_header(client):
    sign_in(client, ADMIN)
    assert client.post("/ask", json={"question": "Import documents for Oman?"}).status_code == 403
    assert (
        client.post("/ask", json={"question": "Import documents for Oman?"}, headers=CSRF).status_code == 200
    )


def test_admin_guards_prevent_lockout_and_unknown_roles(client):
    sign_in(client, ADMIN)
    assert client.put(f"/admin/users/{ADMIN}", json={"roles": ["Importer"]}, headers=CSRF).status_code == 409
    assert client.put(f"/admin/users/{ADMIN}", json={"disabled": True}, headers=CSRF).status_code == 409
    r = client.post("/admin/users", json={"email": "x@example.com", "roles": ["Superuser"]}, headers=CSRF)
    assert r.status_code == 409 and "unknown roles" in r.json()["error"]["message"]
    assert client.put("/admin/users/nobody@example.com", json={"roles": []}, headers=CSRF).status_code == 404
    users = {u["email"]: u for u in client.get("/admin/users").json()}
    assert users[ADMIN]["config_admin"] is True


def test_invited_user_gets_roles_on_first_sign_in_and_disabled_user_is_signed_out(client):
    sign_in(client, ADMIN)
    r = client.post(
        "/admin/users", json={"email": "Senior@Example.com", "roles": ["QA.Senior"]}, headers=CSRF
    )
    assert r.status_code == 201 and r.json()["email"] == "senior@example.com"

    senior = TestClient(client.app)
    sign_in(senior, "senior@example.com")
    assert senior.get("/auth/me").json()["roles"] == ["QA.Senior"]

    client.put("/admin/users/senior@example.com", json={"disabled": True}, headers=CSRF)
    assert senior.get("/auth/me").status_code == 401
    assert sign_in(senior, "senior@example.com").status_code == 403


def test_roles_survive_a_restart(client):
    sign_in(client, ADMIN)
    client.post("/admin/users", json={"email": "trainer@example.com", "roles": ["Trainer"]}, headers=CSRF)

    import asyncio

    from ghidha_api.accounts import AccountStore

    reloaded = AccountStore(client.app.state.objects, {ADMIN})
    asyncio.run(reloaded.load())
    assert reloaded.roles_for("trainer@example.com") == ["Trainer"]
    assert reloaded.roles_for(ADMIN) == ["Admin"]


class FlakyObjects:
    """Blob store whose next read fails like a cold-start identity error."""

    def __init__(self, inner):
        self.inner, self.fail_next = inner, False

    async def get(self, container, name):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("token not ready")
        return await self.inner.get(container, name)

    async def put(self, *args):
        return await self.inner.put(*args)


def test_storage_error_at_startup_never_wipes_roles():
    import asyncio

    from ghidha_adapters.blob_store import InMemoryObjectStore
    from ghidha_api.accounts import AccountStore

    async def run():
        objects = FlakyObjects(InMemoryObjectStore())
        first = AccountStore(objects, {ADMIN})
        await first.load()
        await first.invite("trainer@example.com", ["Trainer"], ADMIN)

        cold = AccountStore(objects, {ADMIN})
        objects.fail_next = True
        await cold.load()  # read fails: must not look like "no accounts yet"
        assert cold.roles_for(ADMIN) == ["Admin"]
        await cold.record_login("new@example.com", "New", "")  # re-reads before writing
        assert cold.roles_for("trainer@example.com") == ["Trainer"]
        again = AccountStore(objects, {ADMIN})
        await again.load()
        assert again.roles_for("trainer@example.com") == ["Trainer"] and again.get("new@example.com")

    asyncio.run(run())


def test_role_changes_reach_other_replicas_and_are_not_overwritten(monkeypatch):
    import asyncio

    import ghidha_api.accounts as accounts
    from ghidha_adapters.blob_store import InMemoryObjectStore

    async def run():
        objects = InMemoryObjectStore()
        a, b = accounts.AccountStore(objects, {ADMIN}), accounts.AccountStore(objects, {ADMIN})
        await a.load()
        await a.invite("officer@example.com", ["QA.Officer"], ADMIN)
        await b.load()
        await a.update("officer@example.com", ADMIN, roles=None, disabled=True)

        await b.refresh()  # still fresh: may serve the old copy for up to REFRESH_S
        assert b.get("officer@example.com").disabled is False
        monkeypatch.setattr(accounts, "REFRESH_S", 0.0)
        await b.refresh()
        assert b.get("officer@example.com").disabled is True

        await b.record_login("other@example.com", "", "")  # B's write keeps A's change
        assert (await a._read())["officer@example.com"].disabled is True

    asyncio.run(run())


def test_dev_sign_in_only_in_local(monkeypatch):
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        assert c.post("/auth/dev", json={"email": "dev@example.com"}).status_code == 200
        assert c.get("/auth/me").json()["method"] == "dev"

    monkeypatch.setenv("GHIDHA_ENV", "dev")
    with TestClient(create_app()) as c:
        assert c.post("/auth/dev", json={"email": "dev@example.com"}).status_code == 404


def test_session_key_is_generated_once_and_shared_by_replicas():
    import asyncio

    from ghidha_adapters.blob_store import InMemoryObjectStore
    from ghidha_api.accounts import load_session_key

    async def run():
        objects = InMemoryObjectStore()
        first, second = await load_session_key(objects, ""), await load_session_key(objects, "")
        assert first == second and len(first) >= 48
        assert await load_session_key(objects, "configured-override") == "configured-override"
        broken = FlakyObjects(objects)
        broken.fail_next = True
        assert await load_session_key(broken, "") != first  # storage down: a local key, no crash

    asyncio.run(run())


def test_web_ui_served_with_spa_fallback_and_security_headers(monkeypatch, tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    (tmp_path / "assets" / "app-123.js").write_text("console.log(1)")
    monkeypatch.setenv("GHIDHA_WEB_DIST_DIR", str(tmp_path))
    from ghidha_api.main import create_app

    with TestClient(create_app()) as c:
        assert c.get("/", follow_redirects=False).headers["location"] == "/app/"
        page = c.get("/app/cases/123")  # client-side route
        assert page.status_code == 200 and "root" in page.text
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert page.headers["cache-control"] == "no-cache"
        asset = c.get("/app/assets/app-123.js")
        assert "immutable" in asset.headers["cache-control"]
        escaped = c.get("/app/%2e%2e/%2e%2e/%2e%2e/%2e%2e/etc/hostname")
        assert "root" in escaped.text  # outside the UI folder: index.html, never the file
