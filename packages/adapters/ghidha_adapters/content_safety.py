"""Azure AI Content Safety: Prompt Shields on input, text analysis on output. Entra ID auth."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from .identity import get_credential

SCOPE = "https://cognitiveservices.azure.com/.default"


class _Client:
    def __init__(
        self, endpoint: str, api_version: str, credential: Any, transport: httpx.AsyncBaseTransport | None
    ):
        self.endpoint = endpoint.rstrip("/")
        self.api_version = api_version
        self.credential = credential or get_credential()
        self.transport = transport

    async def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        token = (await asyncio.to_thread(self.credential.get_token, SCOPE)).token
        async with httpx.AsyncClient(timeout=5, transport=self.transport) as client:
            resp = await client.post(
                f"{self.endpoint}/contentsafety/{path}?api-version={self.api_version}",
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            )
        resp.raise_for_status()
        return dict(resp.json())


class AzurePromptShield:
    def __init__(
        self,
        endpoint: str,
        api_version: str = "2024-09-01",
        fail_closed: bool = False,
        credential: Any = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.client = _Client(endpoint, api_version, credential, transport)
        self.fail_closed = fail_closed

    async def attack_detected(self, user_prompt: str, documents: list[str]) -> bool:
        try:
            data = await self.client.post(
                "text:shieldPrompt",
                {"userPrompt": user_prompt[:10000], "documents": [d[:10000] for d in documents]},
            )
        except httpx.HTTPError:
            # The outcome never comes from a model, so failing open costs little; the output
            # guard still runs. Set fail_closed=True to refuse instead.
            return self.fail_closed
        if data.get("userPromptAnalysis", {}).get("attackDetected"):
            return True
        return any(d.get("attackDetected") for d in data.get("documentsAnalysis", []))


class AzureOutputScreen:
    """Screens model output; categories at or above `severity` are reported as harmful."""

    def __init__(
        self,
        endpoint: str,
        api_version: str = "2024-09-01",
        severity: int = 4,
        fail_closed: bool = False,
        credential: Any = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.client = _Client(endpoint, api_version, credential, transport)
        self.severity = severity
        self.fail_closed = fail_closed

    async def harmful(self, text: str) -> list[str]:
        try:
            data = await self.client.post(
                "text:analyze",
                {
                    "text": text[:10000],
                    "categories": ["Hate", "SelfHarm", "Sexual", "Violence"],
                    "outputType": "FourSeverityLevels",
                },
            )
        except httpx.HTTPError:
            return ["screen_unavailable"] if self.fail_closed else []
        return [
            c["category"] for c in data.get("categoriesAnalysis", []) if c.get("severity", 0) >= self.severity
        ]
