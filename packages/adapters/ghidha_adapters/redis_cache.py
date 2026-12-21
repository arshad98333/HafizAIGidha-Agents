"""Azure Managed Redis cache adapter (exact-answer cache, Entra ID or connection string)."""

from __future__ import annotations

from typing import Any


class RedisCache:
    def __init__(self, client: Any, prefix: str = "ghidha:"):
        self.client = client  # redis.asyncio.Redis
        self.prefix = prefix

    async def get(self, key: str) -> str | None:
        try:
            value = await self.client.get(self.prefix + key)
        except Exception:  # cache outage must never fail a request
            return None
        if value is None:
            return None
        return value.decode() if isinstance(value, bytes) else str(value)

    async def set(self, key: str, value: str, ttl_s: int) -> None:
        try:
            await self.client.set(self.prefix + key, value, ex=ttl_s)
        except Exception:
            return None
