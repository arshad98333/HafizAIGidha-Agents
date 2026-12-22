"""Azure Managed Redis counters for per-account token usage (Entra ID, no access key).

INCRBY + EXPIRE in one pipeline per period key, so every replica adds to the same number and old
periods expire on their own. Errors propagate: the caller decides to fail open and logs it."""

from __future__ import annotations

from typing import Any


class RedisUsageCounter:
    def __init__(self, client: Any, prefix: str = "ghidha:") -> None:
        self.client = client  # redis.asyncio.Redis
        self.prefix = prefix

    async def add(self, keys: list[tuple[str, int]], tokens: int) -> None:
        pipe = self.client.pipeline(transaction=False)
        for key, ttl_s in keys:
            pipe.incrby(self.prefix + key, tokens)
            pipe.expire(self.prefix + key, ttl_s)
        await pipe.execute()

    async def get(self, keys: list[str]) -> list[int]:
        values = await self.client.mget([self.prefix + k for k in keys])
        return [int(v) if v is not None else 0 for v in values]
