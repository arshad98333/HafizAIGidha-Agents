"""Answer caches.

- Exact-match cache (on by default): key = hash(normalised question, jurisdictions,
  tenant, corpus version, prompt version, rule-pack version). Any version change is a miss,
  so a corpus or prompt release never serves a stale answer.
- Semantic cache (off by default, `semantic_cache_enabled`): returns a cached answer for a
  near-identical question in the same jurisdiction and corpus version. Off for advice
  because "can I import chilled yogurt" and "can I import frozen yogurt" look alike and
  need different answers. The threshold is deliberately high.

Only `answered` (verified) results are cached. Production uses Azure Managed Redis
(`ghidha_adapters.redis_cache.RedisCache`) through the same `Cache` port.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from ghidha_rag.embeddings_local import cosine, embed_one
from ghidha_rag.normalize import match_form


class InMemoryCache:
    """TTL + LRU, for local runs and tests."""

    def __init__(self, max_items: int = 5000):
        self.max_items = max_items
        self._data: OrderedDict[str, tuple[float, str]] = OrderedDict()

    async def get(self, key: str) -> str | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires < time.monotonic():
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    async def set(self, key: str, value: str, ttl_s: int) -> None:
        self._data[key] = (time.monotonic() + ttl_s, value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_items:
            self._data.popitem(last=False)


def cache_key(
    question: str,
    *,
    jurisdictions: list[str],
    tenant_id: str,
    corpus_version: str,
    prompt_version: str,
    rule_pack_version: str,
) -> str:
    parts = [
        " ".join(match_form(question).split()),
        ",".join(sorted(jurisdictions)),
        tenant_id,
        corpus_version,
        prompt_version,
        rule_pack_version,
    ]
    return "ask:" + hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


@dataclass
class SemanticEntry:
    vector: list[float]
    scope: str
    value: dict[str, Any]


class SemanticCache:
    def __init__(self, threshold: float = 0.97, max_items: int = 2000):
        self.threshold = threshold
        self.max_items = max_items
        self.entries: list[SemanticEntry] = []

    def lookup(self, question: str, scope: str) -> dict[str, Any] | None:
        v = embed_one(question)
        best, best_sim = None, 0.0
        for e in self.entries:
            if e.scope != scope:
                continue
            sim = cosine(v, e.vector)
            if sim > best_sim:
                best, best_sim = e, sim
        if best is not None and best_sim >= self.threshold:
            return {**best.value, "semantic_similarity": round(best_sim, 4)}
        return None

    def store(self, question: str, scope: str, value: dict[str, Any]) -> None:
        self.entries.append(SemanticEntry(embed_one(question), scope, value))
        if len(self.entries) > self.max_items:
            self.entries.pop(0)


def dumps(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False)
