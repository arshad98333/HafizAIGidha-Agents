"""Keyless Azure: static checks over code and infrastructure, plus offline adapter tests.

The project must never contain or use an API key, account key, SAS token, shared key,
admin password or client secret. These tests fail the build if one appears."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from ghidha_adapters import identity
from ghidha_adapters.blob_store import BlobObjectStore, InMemoryObjectStore

ROOT = Path(__file__).resolve().parents[2]
CODE = [p for p in (ROOT / "packages").rglob("*.py")] + [p for p in (ROOT / "apps").rglob("*.py")]
BICEP = list((ROOT / "infra").rglob("*.bicep"))


class Cred:
    def __init__(self):
        self.scopes = []

    def get_token(self, *scopes):
        self.scopes.extend(scopes)

        class T:
            token = "entra-token"

        return T()


# ------------------------------------------------------------------ static: code


@pytest.mark.parametrize(
    "pattern",
    [
        r"api_key\s*=\s*[\"'](?!unused)",  # a literal API key
        r"AzureKeyCredential",
        r"AZURE_OPENAI_API_KEY",
        r"account_key",
        r"sas_token",
        r"generate_.*_sas",
        r"ClientSecretCredential",
        r"DefaultAzureCredential\(",
        r"\"api-key\"",
    ],
)
def test_no_key_based_auth_in_code(pattern):
    hits = [str(p.relative_to(ROOT)) for p in CODE if re.search(pattern, p.read_text(encoding="utf-8"))]
    assert not hits, f"{pattern} found in {hits}"


def test_every_adapter_uses_the_shared_credential():
    for name in ("azure_openai.py", "azure_search.py", "content_safety.py", "blob_store.py"):
        assert "get_credential" in (ROOT / "packages/adapters/ghidha_adapters" / name).read_text()


# ------------------------------------------------------------------ static: infrastructure


def _bicep(name: str) -> str:
    return (ROOT / "infra/modules" / name).read_text()


def test_no_keys_in_infrastructure():
    for path in BICEP:
        text = path.read_text()
        assert "listKeys(" not in text and "sharedKey" not in text, path.name
        assert not re.search(r"adminPassword|administratorLoginPassword", text), path.name


@pytest.mark.parametrize(
    "module,needle",
    [
        ("ai.bicep", "disableLocalAuth: true"),
        ("search.bicep", "disableLocalAuth: true"),
        ("storage.bicep", "allowSharedKeyAccess: false"),
        ("storage.bicep", "defaultToOAuthAuthentication: true"),
        ("registry.bicep", "adminUserEnabled: false"),
        ("monitoring.bicep", "DisableLocalAuth: true"),
        ("postgres.bicep", "passwordAuth: 'Disabled'"),
        ("redis.bicep", "accessKeysAuthentication: 'Disabled'"),
        ("keyvault.bicep", "enableRbacAuthorization: true"),
        ("containerapps.bicep", "destination: 'azure-monitor'"),
        ("apim.bicep", "identityClientId: 'SystemAssigned'"),
        ("apim.bicep", "subscriptionRequired: false"),
    ],
)
def test_every_service_has_local_auth_disabled(module, needle):
    assert needle in _bicep(module)


def test_apim_validates_entra_tokens_and_uses_managed_identity_to_backends():
    policy = (ROOT / "infra/policies/openai-gateway.xml").read_text()
    assert "validate-azure-ad-token" in policy and "authentication-managed-identity" in policy
    assert "api-key" not in policy


def test_identities_have_the_data_plane_roles_they_need():
    roles = _bicep("roles.bicep")
    for role in (
        "searchIndexDataReader",
        "searchIndexDataContributor",
        "cognitiveServicesOpenAIUser",
        "cognitiveServicesUser",
        "storageBlobDataContributor",
        "acrPull",
        "monitoringMetricsPublisher",
    ):
        assert f"role.{role}" in roles, role


def test_keyless_deny_policies_cover_each_service_and_are_scoped_to_the_v2_group():
    defs = _bicep("keyless-policy-definitions.bicep")
    for alias in (
        "CognitiveServices/accounts/disableLocalAuth",
        "Search/searchServices/disableLocalAuth",
        "Storage/storageAccounts/allowSharedKeyAccess",
        "ContainerRegistry/registries/adminUserEnabled",
        "Insights/components/DisableLocalAuth",
    ):
        assert alias in defs
    main = (ROOT / "infra/main.bicep").read_text()
    assert "module keylessAssignment 'modules/keyless-policy-assignment.bicep' = {\n  scope: rg" in main


@pytest.mark.skipif(
    not (shutil.which("bicep") or Path("/tmp/bicep").exists()), reason="Bicep CLI not installed"
)
def test_compiled_template_has_no_secrets_and_escapes_policy_expressions():
    exe = shutil.which("bicep") or "/tmp/bicep"
    out = subprocess.run(
        [exe, "build", "infra/main.bicep", "--stdout"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    ).stdout
    template = json.loads(out)
    text = json.dumps(template)
    assert "listKeys" not in text and "[[parameters('effect')]" in text
    assert not [p for p, v in template.get("parameters", {}).items() if v.get("type") == "securestring"]


# ------------------------------------------------------------------ identity behaviour


def test_credential_selection(monkeypatch):
    identity.get_credential.cache_clear()
    monkeypatch.setenv("IDENTITY_ENDPOINT", "http://localhost:42356/msi/token")
    monkeypatch.setenv("AZURE_CLIENT_ID", "11111111-2222-3333-4444-555555555555")
    assert type(identity.get_credential()).__name__ == "ManagedIdentityCredential"
    identity.get_credential.cache_clear()
    monkeypatch.delenv("IDENTITY_ENDPOINT")
    assert type(identity.get_credential()).__name__ == "ChainedTokenCredential"
    identity.get_credential.cache_clear()


async def test_redis_credentials_are_an_entra_token_not_a_key():
    cred = Cred()
    provider = identity.EntraRedisCredentials("principal-oid", cred)
    assert provider.get_credentials() == ("principal-oid", "entra-token")
    assert await provider.get_credentials_async() == ("principal-oid", "entra-token")
    assert cred.scopes == ["https://redis.azure.com/.default"] * 2


def test_postgres_uses_an_entra_token_as_password():
    cred = Cred()
    conn = identity.postgres_conninfo("psql.example", "id-api", credential=cred)
    assert "password=entra-token" in conn and "sslmode=require" in conn
    assert cred.scopes == ["https://ossrdbms-aad.database.windows.net/.default"]


def test_scope_registry_covers_every_service():
    assert set(identity.SCOPES) == {"openai", "search", "storage", "redis", "postgres", "monitor", "keyvault"}


# ------------------------------------------------------------------ blob store


async def test_in_memory_store_and_audit_immutability():
    s = InMemoryObjectStore()
    await s.put("evidence", "t/c/log.csv", b"x", "text/csv")
    assert await s.get("evidence", "t/c/log.csv") == b"x"
    await s.put("audit", "t/c/h.json", b"{}", "application/json")
    with pytest.raises(PermissionError):
        await s.put("audit", "t/c/h.json", b"{}", "application/json")


async def test_blob_store_never_overwrites_audit_records():
    calls = []

    class Blob:
        url = "https://st.blob.core.windows.net/c/n"

        def upload_blob(self, data, overwrite, content_settings):
            calls.append(overwrite)

    class Client:
        def get_blob_client(self, container, name):
            return Blob()

    store = BlobObjectStore("https://st.blob.core.windows.net", client=Client())
    await store.put("evidence", "a", b"x", "text/plain")
    await store.put("audit", "b", b"x", "application/json")
    assert calls == [True, False]


def test_blob_store_builds_with_a_token_credential_only():
    store = BlobObjectStore("https://st.blob.core.windows.net", credential=Cred())
    assert store.client.credential is not None and store.client.account_name == "st"


def test_case_evidence_and_audit_record_are_stored():
    from fastapi.testclient import TestClient
    from ghidha_api.main import create_app

    from tests.scenarios.test_case_scenarios import files_for

    with TestClient(create_app()) as c:
        h = {"x-dev-user": "o1", "x-dev-roles": "QA.Officer"}
        cid = c.post("/cases", json={"files": files_for()}, headers=h).json()["case_id"]
        v = c.post(
            f"/cases/{cid}/resume", json={"checkpoint": "H3", "payload": {"action": "approve"}}, headers=h
        ).json()
        keys = set(c.app.state.objects.objects)
        assert ("evidence", f"local/{cid}/log.csv") in keys
        assert ("audit", f"local/{cid}/{v['final']['audit_hash']}.json") in keys
