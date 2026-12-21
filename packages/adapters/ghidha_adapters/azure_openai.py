"""Azure OpenAI chat and embeddings, called through the APIM AI gateway.

Auth: Entra ID bearer token (managed identity in Azure, `az login` locally). The gateway
forwards to the backend pool with its own managed identity, so no API key exists anywhere.
The SDK's own retries are off: APIM owns retries and region failover, the graph owns tier
fallback. One layer per failure, no retry storms.
"""

from __future__ import annotations

import time
from typing import Any

import openai
from azure.identity import get_bearer_token_provider
from ghidha_ports.models import ModelResult, Tier, Usage
from ghidha_ports.ports import Message, ModelError, TokenSink

from .identity import get_credential

COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


def make_client(
    gateway_url: str, api_version: str, timeout_s: float, credential: Any = None
) -> openai.AsyncAzureOpenAI:
    token_provider = get_bearer_token_provider(credential or get_credential(), COGNITIVE_SCOPE)
    return openai.AsyncAzureOpenAI(
        azure_endpoint=gateway_url,
        azure_ad_token_provider=token_provider,
        api_version=api_version,
        max_retries=0,
        timeout=timeout_s,
    )


class AzureChatModel:
    def __init__(
        self, client: openai.AsyncAzureOpenAI, deployment: str, tier: Tier, supports_temperature: bool = False
    ):
        self.client = client
        self.deployment = deployment
        self.tier = tier
        # GPT-5-family reasoning deployments reject `temperature`; send it only when allowed.
        self.supports_temperature = supports_temperature

    async def complete(
        self,
        messages: list[Message],
        *,
        purpose: str,
        max_output_tokens: int,
        json_schema: dict[str, Any] | None = None,
        on_token: TokenSink | None = None,
        temperature: float | None = None,
    ) -> ModelResult:
        kwargs: dict[str, Any] = {
            "model": self.deployment,
            "messages": messages,
            "max_completion_tokens": max_output_tokens,
            "extra_headers": {"x-ghidha-purpose": purpose, "x-ghidha-tier": self.tier},
        }
        if temperature is not None and self.supports_temperature:
            kwargs["temperature"] = temperature
        if json_schema is not None:
            kwargs["response_format"] = {"type": "json_schema", "json_schema": json_schema}
        start = time.perf_counter()
        ttft: float | None = None
        parts: list[str] = []
        usage = Usage()
        try:
            stream = await self.client.chat.completions.create(
                stream=True, stream_options={"include_usage": True}, **kwargs
            )
            async for chunk in stream:
                if chunk.usage is not None:
                    details = getattr(chunk.usage, "prompt_tokens_details", None)
                    usage = Usage(
                        input_tokens=chunk.usage.prompt_tokens,
                        cached_tokens=getattr(details, "cached_tokens", 0) or 0,
                        output_tokens=chunk.usage.completion_tokens,
                    )
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.finish_reason == "content_filter":
                    raise ModelError("content filter", status=400, retryable=False)
                delta = choice.delta.content if choice.delta else None
                if delta:
                    if ttft is None:
                        ttft = (time.perf_counter() - start) * 1000
                    parts.append(delta)
                    if on_token is not None:
                        await on_token(delta)
        except openai.APIStatusError as exc:
            raise ModelError(
                str(exc),
                status=exc.status_code,
                retryable=exc.status_code in (408, 429) or exc.status_code >= 500,
            ) from exc
        except (openai.APIConnectionError, openai.APITimeoutError) as exc:
            raise ModelError(str(exc), status=None) from exc
        return ModelResult(
            text="".join(parts),
            tier=self.tier,
            deployment=self.deployment,
            usage=usage,
            ttft_ms=ttft,
            latency_ms=(time.perf_counter() - start) * 1000,
        )


class AzureEmbedder:
    def __init__(self, client: openai.AsyncAzureOpenAI, deployment: str, dimensions: int):
        self.client = client
        self.deployment = deployment
        self.dimensions = dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 16):
            resp = await self.client.embeddings.create(
                model=self.deployment, input=texts[i : i + 16], dimensions=self.dimensions
            )
            out.extend(d.embedding for d in resp.data)
        return out
