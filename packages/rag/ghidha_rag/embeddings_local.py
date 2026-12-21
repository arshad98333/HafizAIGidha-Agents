"""Deterministic offline embedder: hashed character n-grams of the normalised text.

This is the vector arm of the local hybrid retriever and the embedder for MMR, semantic
cache and tests. It captures spelling-level similarity (Arabic morphology, typos), not
meaning, and is not cross-lingual. Production uses the Azure OpenAI embedding deployment
through the same `Embedder` port.
"""

from __future__ import annotations

import hashlib
import math
import re

from .normalize import match_form

DIM = 512


def _grams(text: str, sizes: tuple[int, ...] = (3, 4, 5)) -> list[str]:
    out: list[str] = []
    for word in re.sub(r"[^\w°\-]+", " ", match_form(text)).split():
        w = f" {word} "
        for n in sizes:
            out.extend(w[i : i + n] for i in range(max(1, len(w) - n + 1)))
    return out


def embed_one(text: str, dim: int = DIM) -> list[float]:
    vec = [0.0] * dim
    for g in _grams(text):
        h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "little")
        vec[h % dim] += 1.0 if (h >> 63) == 0 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


class HashingEmbedder:
    def __init__(self, dim: int = DIM):
        self.dim = dim

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [embed_one(t, self.dim) for t in texts]
