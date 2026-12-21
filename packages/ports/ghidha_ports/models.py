"""Shared data models. Pydantic for every boundary: corpus, retrieval, model I/O."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Language = Literal["ar", "en", "mixed"]
Tier = Literal["fast", "strong", "alternate"]
Outcome = Literal["answered", "needs_review", "degraded", "failed", "refused"]


class Chunk(BaseModel):
    """One indexed unit of the legal corpus."""

    id: str  # search-safe document key
    citation_key: str  # stable key the model must cite, e.g. AE-PROFILE:import_clearance
    parent_key: str  # the section the chunk belongs to
    jurisdiction: str  # ISO alpha-2, or "GCC"
    instrument: str
    section: str
    title: str
    text: str  # display text, as published
    match_text: str  # normalised match field
    language: Language
    topics: list[str] = Field(default_factory=list)
    effective_date: str | None = None
    source_url: str | None = None
    source_file: str
    corpus_version: str
    confidence: str | None = None  # verification confidence from the source profile
    # Permission-aware retrieval: "public" or tenant IDs allowed to see this chunk.
    visibility: list[str] = Field(default_factory=lambda: ["public"])
    # Provenance: JSON paths in the source file that this chunk contains.
    json_paths: list[str] = Field(default_factory=list)


class Passage(BaseModel):
    """A retrieved chunk with its scores, handed to the model."""

    citation_key: str
    jurisdiction: str
    title: str
    text: str
    source_url: str | None = None
    score: float = 0.0
    rerank_score: float | None = None
    parent_key: str | None = None
    topics: list[str] = Field(default_factory=list)
    effective_date: str | None = None
    compressed: bool = False
    covers: list[str] = Field(default_factory=list)  # child keys merged into this passage


class Usage(BaseModel):
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


class RetrievalFilter(BaseModel):
    """Metadata filters applied before ranking (never after)."""

    jurisdictions: list[str] = Field(default_factory=list)
    tenant_id: str | None = None  # permission-aware retrieval
    topics: list[str] = Field(default_factory=list)  # any-of
    as_of: str | None = None  # ISO date: only sources in force on that date


class ModelResult(BaseModel):
    text: str
    tier: Tier
    deployment: str
    usage: Usage = Field(default_factory=Usage)
    ttft_ms: float | None = None
    latency_ms: float = 0.0


class QueryUnderstanding(BaseModel):
    """Structured output of the `understand` node."""

    language: Language
    jurisdictions: list[str] = Field(default_factory=list)
    product: str | None = None
    intent: Literal["regulation", "shipment_decision", "out_of_scope", "other"] = "regulation"
    query_msa: str
    query_en: str
