"""Object storage for evidence uploads, exports and the immutable audit record.

Azure Blob Storage with Entra ID only: the account has shared-key access disabled, so there
are no account keys or SAS tokens; the API identity has Storage Blob Data Contributor. The
`audit` container has a time-based immutability policy: written once, never changed.
`InMemoryObjectStore` serves local runs and tests through the same interface.
"""

from __future__ import annotations

import asyncio
from typing import Any, Protocol


class ObjectStore(Protocol):
    async def put(self, container: str, name: str, data: bytes, content_type: str) -> str: ...

    async def get(self, container: str, name: str) -> bytes: ...


class InMemoryObjectStore:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}

    async def put(self, container: str, name: str, data: bytes, content_type: str) -> str:
        if container == "audit" and (container, name) in self.objects:
            raise PermissionError("audit records are immutable")
        self.objects[(container, name)] = (data, content_type)
        return f"memory://{container}/{name}"

    async def get(self, container: str, name: str) -> bytes:
        return self.objects[(container, name)][0]


class BlobObjectStore:
    def __init__(self, account_url: str, credential: Any = None, client: Any = None):
        if client is None:
            from azure.storage.blob import BlobServiceClient

            from .identity import get_credential

            client = BlobServiceClient(account_url, credential=credential or get_credential())
        self.client = client

    async def put(self, container: str, name: str, data: bytes, content_type: str) -> str:
        from azure.storage.blob import ContentSettings

        def _put() -> str:
            blob = self.client.get_blob_client(container, name)
            blob.upload_blob(
                data,
                overwrite=container != "audit",
                content_settings=ContentSettings(content_type=content_type),
            )
            return str(blob.url)

        return await asyncio.to_thread(_put)

    async def get(self, container: str, name: str) -> bytes:
        def _get() -> bytes:
            return bytes(self.client.get_blob_client(container, name).download_blob().readall())

        return await asyncio.to_thread(_get)
