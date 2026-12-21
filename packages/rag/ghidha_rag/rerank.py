"""Rerankers.

- `LexicalReranker`: offline stand-in for a cross-encoder. Scores how much of the
  (expanded) query each passage covers, weighting the title, then blends with the fused
  rank. Deterministic and fast; good enough to test the pipeline and as a fallback.
- `PassThroughReranker`: keeps the order; used when Azure AI Search's semantic ranker
  (a multilingual cross-encoder) already reranked inside the search call.
"""

from __future__ import annotations

import math

from ghidha_ports.models import Passage

from .glossary import expand_query
from .normalize import tokens


class LexicalReranker:
    def __init__(self, title_weight: float = 2.0, rank_weight: float = 0.35):
        self.title_weight = title_weight
        self.rank_weight = rank_weight

    async def rerank(self, query: str, passages: list[Passage]) -> list[Passage]:
        q = set(tokens(query) + tokens(" ".join(expand_query(query))))
        if not q or not passages:
            return passages
        n = len(passages)
        scored = []
        for i, p in enumerate(passages):
            title = set(tokens(p.title))
            body = set(tokens(p.text))
            cover = (self.title_weight * len(q & title) + len(q & body)) / ((self.title_weight + 1) * len(q))
            prior = 1 - math.log1p(i) / math.log1p(n)
            score = (1 - self.rank_weight) * cover + self.rank_weight * prior
            scored.append(p.model_copy(update={"rerank_score": round(4 * score, 4)}))
        scored.sort(key=lambda p: p.rerank_score or 0, reverse=True)
        return scored


class PassThroughReranker:
    async def rerank(self, query: str, passages: list[Passage]) -> list[Passage]:
        return passages
