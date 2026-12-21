"""Interfaces the adapters implement. Graph and domain code depend only on these."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from .models import ModelResult, Passage, RetrievalFilter, Tier

TokenSink = Callable[[str], Awaitable[None]]
Message = dict[str, str]


class ModelError(Exception):
    """A model call failed after the gateway's own retry (429, 5xx, timeout, filter)."""

    def __init__(self, message: str, status: int | None = None, retryable: bool = True):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class ChatModel(Protocol):
    tier: Tier
    deployment: str

    async def complete(
        self,
        messages: list[Message],
        *,
        purpose: str,
        max_output_tokens: int,
        json_schema: dict[str, Any] | None = None,
        on_token: TokenSink | None = None,
        temperature: float | None = None,
    ) -> ModelResult: ...


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class Retriever(Protocol):
    corpus_version: str

    async def search(
        self,
        queries: list[str],
        *,
        jurisdictions: list[str],
        top: int = 50,
        flt: RetrievalFilter | None = None,
    ) -> list[Passage]: ...


class Reranker(Protocol):
    async def rerank(self, query: str, passages: list[Passage]) -> list[Passage]: ...


class PromptShield(Protocol):
    async def attack_detected(self, user_prompt: str, documents: list[str]) -> bool: ...


class OutputScreen(Protocol):
    """Content Safety on model output: returns the harm categories found (empty = clean)."""

    async def harmful(self, text: str) -> list[str]: ...


class Cache(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str, ttl_s: int) -> None: ...


class RetrievalUnavailable(Exception):
    """The retriever failed or timed out."""
