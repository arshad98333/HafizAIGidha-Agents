"""Retrieval: hybrid search, fallback retriever and the optimisation pipeline.

Pipeline (one call per question, every stage timed and traced):

    query rewrite (graph) → expansion (glossary) → hybrid search (BM25 + vector, RRF)
    with metadata + permission filters → rerank → dedup → MMR diversity
    → parent expansion → compression to the token budget → top-k → LLM

`LocalRetriever` runs the whole thing offline. In Azure the search step is Azure AI Search
(BM25 + vectors + semantic ranker); the rest of the pipeline is identical.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ghidha_ports.models import Chunk, Passage, RetrievalFilter
from ghidha_ports.ports import Reranker, RetrievalUnavailable, Retriever

from .context import dedup, expand_to_parent, fit_budget, mmr
from .embeddings_local import cosine, embed_one
from .glossary import expand_query
from .normalize import tokens

RRF_K = 60
# Weight of the local (hashed n-gram) vector arm in fusion. Tuned on the golden-set DEV split
# only (evals/runners/golden_eval.py --tune); the Azure embedding model gets its own weight.
VECTOR_WEIGHT = 0.25  # dev-split grid {1, .75, .5, .25, 0} → best MRR at 0.25 (2026-12-21)
TOKEN_BUDGET = 6000
CHARS_PER_TOKEN = 4


def rrf(
    rankings: Sequence[Sequence[str]], k: int = RRF_K, weights: Sequence[float] | None = None
) -> list[tuple[str, float]]:
    """(Weighted) reciprocal rank fusion."""
    scores: dict[str, float] = defaultdict(float)
    for i, ranking in enumerate(rankings):
        w = weights[i] if weights else 1.0
        for rank, key in enumerate(ranking):
            scores[key] += w / (k + rank + 1)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)


def retrieval_confidence(passages: Sequence[Passage]) -> float:
    """0..1 from the top rerank score (0..4 scale) or, without one, the fused RRF score."""
    if not passages:
        return 0.0
    top = passages[0]
    if top.rerank_score is not None:
        return max(0.0, min(1.0, top.rerank_score / 4.0))
    return max(0.0, min(1.0, top.score / (2.0 / (RRF_K + 1))))


def select_passages(
    passages: Sequence[Passage], *, top_n: int = 8, token_budget: int = TOKEN_BUDGET
) -> list[Passage]:
    out: list[Passage] = []
    seen: set[str] = set()
    used = 0
    for p in passages:
        if p.citation_key in seen:
            continue
        cost = len(p.text) // CHARS_PER_TOKEN + 1
        if used + cost > token_budget:
            continue
        out.append(p)
        seen.add(p.citation_key)
        used += cost
        if len(out) >= top_n:
            break
    return out


def allowed(c: Chunk, jurisdictions: list[str], flt: RetrievalFilter | None) -> bool:
    if jurisdictions and c.jurisdiction not in jurisdictions and c.jurisdiction != "GCC":
        return False
    if flt is None:
        return "public" in c.visibility
    tenant_ok = "public" in c.visibility or (flt.tenant_id in c.visibility)
    if not tenant_ok:
        return False
    if flt.topics and not set(flt.topics) & set(c.topics):
        return False
    return not (flt.as_of and c.effective_date and c.effective_date > flt.as_of)


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.4, b: float = 0.75):
        self.docs = docs
        self.k1, self.b = k1, b
        self.avgdl = sum(len(d) for d in docs) / max(1, len(docs))
        self.tf = [Counter(d) for d in docs]
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, doc in zip(self.tf, self.docs, strict=True):
            s = 0.0
            dl = len(doc)
            for t in query:
                if t not in tf:
                    continue
                f = tf[t]
                s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            out.append(s)
        return out


def _passage(c: Chunk, score: float) -> Passage:
    return Passage(
        citation_key=c.citation_key,
        jurisdiction=c.jurisdiction,
        title=c.title,
        text=c.text,
        source_url=c.source_url,
        score=score,
        parent_key=c.parent_key,
        topics=c.topics,
        effective_date=c.effective_date,
    )


class LocalRetriever:
    """Hybrid BM25 + vector search over the shipped corpus, with pre-ranking filters."""

    def __init__(self, chunks: list[Chunk], mode: str = "hybrid", vector_weight: float = VECTOR_WEIGHT):
        if not chunks:
            raise ValueError("empty corpus")
        if mode not in ("hybrid", "bm25", "vector"):
            raise ValueError(mode)
        self.chunks = chunks
        self.mode = mode
        self.vector_weight = vector_weight
        self.corpus_version = chunks[0].corpus_version
        self.bm25 = BM25([tokens(c.title + " " + c.match_text) for c in chunks])
        self.vectors = [embed_one(c.title + " " + c.text[:2000]) for c in chunks]
        self.by_key = {c.citation_key: c for c in chunks}
        self.siblings: dict[str, list[str]] = defaultdict(list)
        for c in chunks:
            self.siblings[c.parent_key].append(c.citation_key)

    @classmethod
    def from_corpus_dir(
        cls, corpus_dir: Path, mode: str = "hybrid", vector_weight: float = VECTOR_WEIGHT
    ) -> LocalRetriever:
        version = (corpus_dir / "LATEST").read_text().strip()
        lines = (corpus_dir / version / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
        return cls([Chunk.model_validate(json.loads(line)) for line in lines if line], mode, vector_weight)

    def _bm25(self, query: str, ok: set[int]) -> list[str]:
        q = tokens(query) + tokens(" ".join(expand_query(query)))
        if not q:
            return []
        scored = [(s, i) for i, s in enumerate(self.bm25.scores(q)) if i in ok and s > 0]
        scored.sort(reverse=True)
        return [self.chunks[i].citation_key for _, i in scored]

    def _vector(self, query: str, ok: set[int], top: int) -> list[str]:
        qv = embed_one(" ".join([query, *expand_query(query)]))
        scored = [(cosine(qv, self.vectors[i]), i) for i in ok]
        scored.sort(reverse=True)
        return [self.chunks[i].citation_key for s, i in scored[:top] if s > 0.05]

    async def search(
        self,
        queries: list[str],
        *,
        jurisdictions: list[str],
        top: int = 50,
        flt: RetrievalFilter | None = None,
    ) -> list[Passage]:
        ok = {i for i, c in enumerate(self.chunks) if allowed(c, jurisdictions, flt)}
        rankings: list[list[str]] = []
        weights: list[float] = []
        for q in queries:
            if not q.strip():
                continue
            if self.mode in ("hybrid", "bm25"):
                rankings.append(self._bm25(q, ok)[:top])
                weights.append(1.0)
            if self.mode in ("hybrid", "vector"):
                rankings.append(self._vector(q, ok, top))
                weights.append(self.vector_weight)
        return [_passage(self.by_key[k], s) for k, s in rrf(rankings, weights=weights)[:top]]


class FallbackRetriever:
    """Primary retriever (Azure AI Search) with a timeout; on failure, the local index.

    The local index ships in the container image, so a search outage degrades recall but
    never blocks an answer. `last_used` records which one served the request."""

    def __init__(self, primary: Retriever, secondary: Retriever, timeout_s: float = 3.0):
        self.primary = primary
        self.secondary = secondary
        self.timeout_s = timeout_s
        self.corpus_version = primary.corpus_version
        self.last_used = "primary"

    async def search(
        self,
        queries: list[str],
        *,
        jurisdictions: list[str],
        top: int = 50,
        flt: RetrievalFilter | None = None,
    ) -> list[Passage]:
        try:
            result = await asyncio.wait_for(
                self.primary.search(queries, jurisdictions=jurisdictions, top=top, flt=flt),
                self.timeout_s,
            )
            self.last_used = "primary"
            return result
        except Exception:  # timeout, HTTP error, auth error: all fall back
            self.last_used = "secondary"
            try:
                return await self.secondary.search(queries, jurisdictions=jurisdictions, top=top, flt=flt)
            except Exception as exc:
                raise RetrievalUnavailable("primary and secondary retrievers failed") from exc


@dataclass
class RetrievalResult:
    passages: list[Passage]
    confidence: float
    candidates: int
    timings_ms: dict[str, float] = field(default_factory=dict)
    served_by: str = "primary"

    def diagnostics(self) -> dict[str, Any]:
        return {
            "candidates": self.candidates,
            "kept": len(self.passages),
            "confidence": round(self.confidence, 3),
            "timings_ms": self.timings_ms,
            "served_by": self.served_by,
            "compressed": [p.citation_key for p in self.passages if p.compressed],
        }


class RetrievalPipeline:
    def __init__(
        self,
        retriever: Retriever,
        reranker: Reranker,
        *,
        top_k: int = 6,
        rerank_top: int = 50,
        token_budget: int = TOKEN_BUDGET,
        use_mmr: bool = True,
        use_parent: bool = True,
    ):
        self.retriever = retriever
        self.reranker = reranker
        self.top_k = top_k
        self.rerank_top = rerank_top
        self.token_budget = token_budget
        self.use_mmr = use_mmr
        self.use_parent = use_parent

    @property
    def corpus_version(self) -> str:
        return self.retriever.corpus_version

    def _diversify(self, ranked: list[Passage], question: str, jurisdictions: list[str]) -> list[Passage]:
        """Dedup + MMR. For comparison questions (2+ jurisdictions) both run *within* each
        jurisdiction and the results are interleaved, so near-identical passages from different
        countries (e.g. the same GSO list) are never treated as duplicates of each other."""

        def one(group: list[Passage], k: int) -> list[Passage]:
            unique = dedup(group)
            return mmr(question, unique[: k * 3], k * 2) if self.use_mmr else unique

        if len(jurisdictions) < 2:
            return one(ranked, self.top_k)
        groups = {
            j: one([p for p in ranked if p.jurisdiction == j], max(2, self.top_k // len(jurisdictions)))
            for j in jurisdictions
        }
        out: list[Passage] = []
        for i in range(max((len(g) for g in groups.values()), default=0)):
            out.extend(g[i] for g in groups.values() if i < len(g))
        return out

    async def run(
        self,
        queries: list[str],
        *,
        question: str,
        jurisdictions: list[str],
        flt: RetrievalFilter | None = None,
    ) -> RetrievalResult:
        t: dict[str, float] = {}
        start = time.perf_counter()
        hits = await self.retriever.search(queries, jurisdictions=jurisdictions, top=self.rerank_top, flt=flt)
        t["search"] = (time.perf_counter() - start) * 1000
        mark = time.perf_counter()
        ranked = await self.reranker.rerank(question, hits[: self.rerank_top])
        t["rerank"] = (time.perf_counter() - mark) * 1000
        mark = time.perf_counter()
        diverse = self._diversify(ranked, question, jurisdictions)
        local = getattr(self.retriever, "secondary", self.retriever)
        if self.use_parent and isinstance(local, LocalRetriever):
            diverse = expand_to_parent(diverse, local.by_key, local.siblings)
        final = fit_budget(diverse, question, top_k=self.top_k, token_budget=self.token_budget)
        t["context"] = (time.perf_counter() - mark) * 1000
        return RetrievalResult(
            passages=final,
            confidence=retrieval_confidence(ranked),
            candidates=len(hits),
            timings_ms={k: round(v, 2) for k, v in t.items()},
            served_by=getattr(self.retriever, "last_used", "primary"),
        )
