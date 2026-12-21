"""Keyless identity: one place that decides how this process proves who it is to Azure.

No API keys, connection-string secrets, SAS tokens, account keys or passwords exist in
this project. Every Azure call presents a Microsoft Entra ID token:

| Where                    | Credential                                                     |
|--------------------------|----------------------------------------------------------------|
| Container Apps (dev/stg/prod) | user-assigned managed identity (`AZURE_CLIENT_ID`)        |
| GitHub Actions           | OIDC workload identity federation (no stored secret)           |
| Developer laptop         | `az login` / `azd auth login` (Azure CLI / Developer CLI)      |

`get_credential()` returns a cached credential; adapters never construct their own.
Token scopes per service are listed in `SCOPES` so a reviewer can audit them in one place.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from azure.identity import (
    AzureCliCredential,
    AzureDeveloperCliCredential,
    ChainedTokenCredential,
    ManagedIdentityCredential,
    WorkloadIdentityCredential,
)
from redis.credentials import CredentialProvider

SCOPES: dict[str, str] = {
    "openai": "https://cognitiveservices.azure.com/.default",  # Azure OpenAI via APIM + Content Safety
    "search": "https://search.azure.com/.default",
    "storage": "https://storage.azure.com/.default",
    "redis": "https://redis.azure.com/.default",
    "postgres": "https://ossrdbms-aad.database.windows.net/.default",
    "monitor": "https://monitor.azure.com/.default",
    "keyvault": "https://vault.azure.net/.default",
}


def _in_azure() -> bool:
    return bool(os.environ.get("IDENTITY_ENDPOINT") or os.environ.get("MSI_ENDPOINT"))


@lru_cache(maxsize=1)
def get_credential() -> Any:
    """Managed identity when running in Azure; workload identity in CI; developer CLIs locally.

    Deliberately not `DefaultAzureCredential`: it would also try environment-variable client
    secrets, which this project forbids, and interactive browser login on servers."""
    client_id = os.environ.get("AZURE_CLIENT_ID")
    if _in_azure():
        return ManagedIdentityCredential(client_id=client_id) if client_id else ManagedIdentityCredential()
    if os.environ.get("AZURE_FEDERATED_TOKEN_FILE"):
        return WorkloadIdentityCredential()
    return ChainedTokenCredential(AzureDeveloperCliCredential(), AzureCliCredential())


def token(scope_name: str, credential: Any = None) -> str:
    return str((credential or get_credential()).get_token(SCOPES[scope_name]).token)


class EntraRedisCredentials(CredentialProvider):
    """redis-py `CredentialProvider` for Azure Managed Redis with Entra ID (access keys are
    disabled on the server). Username = the identity's object (principal) ID; password = an
    Entra token. A fresh token is fetched for every new connection; the client is created
    with a connection max-age below the token lifetime so pooled connections re-authenticate.
    """

    def __init__(self, principal_id: str, credential: Any = None):
        self.principal_id = principal_id
        self.credential = credential

    def get_credentials(self) -> tuple[str, str]:
        return self.principal_id, token("redis", self.credential)

    async def get_credentials_async(self) -> tuple[str, str]:
        import asyncio

        return await asyncio.to_thread(self.get_credentials)


def postgres_conninfo(host: str, user: str, database: str = "ghidha", credential: Any = None) -> str:
    """libpq connection string with an Entra token as the password (password auth is disabled
    on the server). Call per new connection; tokens last ~60-90 minutes."""
    pw = token("postgres", credential)
    return f"host={host} port=5432 dbname={database} user={user} password={pw} sslmode=require"
