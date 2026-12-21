"""Post-retrieval context engineering: dedup, MMR diversity, parent expansion, compression.

Order in the pipeline: rerank → dedup → MMR → parent expansion → compression → top-k.
Every step is deterministic and keeps citation keys stable.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ghidha_ports.models import Chunk, Passage

from .embeddings_local import cosine, embed_one
from .normalize import tokens

CHARS_PER_TOKEN = 4


def shingles(text: str, n: int = 5) -> set[str]:
    toks = tokens(text)
    return {" ".join(toks[i : i + n]) for i in range(max(1, len(toks) - n + 1))}


def jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def dedup(passages: Sequence[Passage], threshold: float = 0.9) -> list[Passage]:
    """Drop near-duplicates (e.g. the same GSO standards list repeated per country).

    The body is compared without the title line, so two countries' identical lists match."""
    kept: list[Passage] = []
    sigs: list[set[str]] = []
    for p in passages:
        body = p.text.split("\n", 1)[-1]
        sig = shingles(body)
        if any(jaccard(sig, s) >= threshold for s in sigs):
            continue
        kept.append(p)
        sigs.append(sig)
    return kept


def mmr(query: str, passages: Sequence[Passage], k: int, lam: float = 0.75) -> list[Passage]:
    """Maximal marginal relevance: relevance (rank) traded against redundancy."""
    if len(passages) <= 1:
        return list(passages)
    q = embed_one(query)
    vecs = [embed_one(p.title + " " + p.text[:1500]) for p in passages]
    rel = [cosine(q, v) for v in vecs]
    # Blend embedding relevance with the upstream rank so the reranker's order dominates.
    n = len(passages)
    rel = [0.5 * r + 0.5 * (1 - i / n) for i, r in enumerate(rel)]
    chosen: list[int] = [0]
    while len(chosen) < min(k, n):
        best, best_score = -1, float("-inf")
        for i in range(n):
            if i in chosen:
                continue
            redundancy = max(cosine(vecs[i], vecs[j]) for j in chosen)
            score = lam * rel[i] - (1 - lam) * redundancy
            if score > best_score:
                best, best_score = i, score
        chosen.append(best)
    return [passages[i] for i in chosen]


def expand_to_parent(
    passages: Sequence[Passage],
    chunks: dict[str, Chunk],
    siblings: dict[str, list[str]],
    max_parent_tokens: int = 1200,
) -> list[Passage]:
    """Parent-document retrieval: a matching child brings its whole section when the section
    is small enough. The merged passage is cited by the section's key (e.g.
    `BH-PROFILE:import_clearance`) and lists the child keys it covers."""
    out: list[Passage] = []
    used: set[str] = set()
    for p in passages:
        if p.citation_key in used:
            continue
        parent = p.parent_key or ""
        sibs = siblings.get(parent, [])
        if len(sibs) > 1:
            full = "\n\n".join(chunks[k].text for k in sibs if k in chunks)
            if len(full) // CHARS_PER_TOKEN <= max_parent_tokens:
                used.update(sibs)
                first = chunks[sibs[0]]
                title = first.title.split(" · ")[0] + " · " + parent.split(":", 1)[-1].replace("_", " ")
                out.append(
                    p.model_copy(
                        update={"text": full, "citation_key": parent, "title": title, "covers": list(sibs)}
                    )
                )
                continue
        used.add(p.citation_key)
        out.append(p)
    return out


def compress(passage: Passage, query: str, max_chars: int) -> Passage:
    """Extractive compression: keep the title and the lines that share terms with the query
    (plus one line of context each), within `max_chars`. Never rewrites text."""
    if len(passage.text) <= max_chars:
        return passage
    q = set(tokens(query))
    lines = passage.text.split("\n")
    keep = {0}
    for i, line in enumerate(lines):
        if q & set(tokens(line)):
            keep.update({i - 1, i, i + 1})
    picked: list[str] = []
    size = 0
    for i in sorted(j for j in keep if 0 <= j < len(lines)):
        if size + len(lines[i]) + 1 > max_chars:
            break
        picked.append(lines[i])
        size += len(lines[i]) + 1
    # nothing matched: keep the head
    text = passage.text[:max_chars] if len(picked) <= 1 else "\n".join(picked)
    return passage.model_copy(update={"text": re.sub(r"\n{3,}", "\n\n", text), "compressed": True})


def fit_budget(passages: Sequence[Passage], query: str, *, top_k: int, token_budget: int) -> list[Passage]:
    """Top-k within a token budget; compress the tail rather than dropping it."""
    out: list[Passage] = []
    used = 0
    for p in passages[:top_k]:
        room = token_budget - used
        if room < 150:
            break
        cost = len(p.text) // CHARS_PER_TOKEN + 1
        if cost > room or cost > token_budget // 3:
            p = compress(p, query, min(room, token_budget // 3) * CHARS_PER_TOKEN)
            cost = len(p.text) // CHARS_PER_TOKEN + 1
        out.append(p)
        used += cost
    return out
