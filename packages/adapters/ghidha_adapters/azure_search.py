"""Azure AI Search hybrid retriever and index management (REST, Entra ID auth).

Per query: BM25 (ar.microsoft analyzer + normalised match field + synonym map) and vector
search, fused by the service with RRF, then the semantic ranker reranks the top 50.
Across the MSA and English rewrites we fuse again in code with the same RRF.
Filters (jurisdiction, corpus version) run before ranking.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
from ghidha_ports.models import Chunk, Passage, RetrievalFilter
from ghidha_ports.ports import Embedder
from ghidha_rag.index_schema import ALIAS, SYNONYM_MAP, index_name
from ghidha_rag.normalize import match_form
from ghidha_rag.retrieval import rrf

from .identity import get_credential

SEARCH_SCOPE = "https://search.azure.com/.default"


class _Rest:
    def __init__(
        self,
        endpoint: str,
        api_version: str,
        credential: Any = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.endpoint = endpoint.rstrip("/")
        self.api_version = api_version
        self.credential = credential or get_credential()
        self.transport = transport  # injected in offline tests

    def _headers(self) -> dict[str, str]:
        token = self.credential.get_token(SEARCH_SCOPE).token
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    async def request(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        url = f"{self.endpoint}{path}"
        sep = "&" if "?" in path else "?"
        headers = await asyncio.to_thread(self._headers)
        async with httpx.AsyncClient(timeout=30, transport=self.transport) as client:
            resp = await client.request(
                method, f"{url}{sep}api-version={self.api_version}", headers=headers, json=body
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"AI Search {method} {path}: {resp.status_code} {resp.text[:500]}")
        return resp.json() if resp.content else {}


def _odata_in(field: str, values: list[str]) -> str:
    safe = ",".join(v.replace("'", "").replace(",", "") for v in values)
    return f"search.in({field}, '{safe}', ',')"


def build_filter(jurisdictions: list[str], flt: RetrievalFilter | None) -> str:
    """OData filter applied before ranking: jurisdiction, permissions, topics, date in force."""
    parts = []
    if jurisdictions:
        parts.append(_odata_in("jurisdiction", [*jurisdictions, "GCC"]))
    tenant = (flt.tenant_id if flt else None) or ""
    allowed = ["public", tenant] if tenant else ["public"]
    parts.append("visibility/any(v: " + _odata_in("v", allowed) + ")")
    if flt and flt.topics:
        parts.append("topics/any(t: " + _odata_in("t", flt.topics) + ")")
    if flt and flt.as_of:
        safe = flt.as_of.replace("'", "")[:10]
        parts.append(f"(effective_date eq null or effective_date le '{safe}')")
    return " and ".join(parts)


class AzureSearchRetriever:
    def __init__(
        self,
        endpoint: str,
        index: str,
        api_version: str,
        embedder: Embedder,
        corpus_version: str,
        semantic: bool = True,
        credential: Any = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.rest = _Rest(endpoint, api_version, credential, transport)
        self.index = index
        self.embedder = embedder
        self.corpus_version = corpus_version
        self.semantic = semantic

    async def _one(self, query: str, vector: list[float], flt: str | None, top: int) -> list[dict[str, Any]]:
        body: dict[str, Any] = {
            "search": f"{query} {match_form(query)}",
            "searchFields": "text,match_text,title",
            "select": "citation_key,parent_key,jurisdiction,title,text,source_url,topics,effective_date",
            "top": top,
            "vectorQueries": [{"kind": "vector", "vector": vector, "fields": "text_vector", "k": top}],
        }
        if flt:
            body["filter"] = flt
        if self.semantic:
            body.update({"queryType": "semantic", "semanticConfiguration": "legal-semantic"})
        data = await self.rest.request("POST", f"/indexes/{self.index}/docs/search", body)
        return list(data.get("value", []))

    async def search(
        self,
        queries: list[str],
        *,
        jurisdictions: list[str],
        top: int = 50,
        flt: RetrievalFilter | None = None,
    ) -> list[Passage]:
        queries = [q for q in dict.fromkeys(queries) if q.strip()]
        vectors = await self.embedder.embed(queries)
        odata = build_filter(jurisdictions, flt)
        results = await asyncio.gather(
            *(self._one(q, v, odata, top) for q, v in zip(queries, vectors, strict=True))
        )
        docs: dict[str, dict[str, Any]] = {}
        rankings = []
        for res in results:
            ranked = sorted(res, key=lambda d: d.get("@search.rerankerScore") or 0, reverse=True)
            ranked = [d for d in ranked if "citation_key" in d]
            rankings.append([d["citation_key"] for d in ranked])
            for d in ranked:
                prev = docs.get(d["citation_key"])
                if prev is None or (d.get("@search.rerankerScore") or 0) > (
                    prev.get("@search.rerankerScore") or 0
                ):
                    docs[d["citation_key"]] = d
        return [
            Passage(
                citation_key=k,
                jurisdiction=docs[k]["jurisdiction"],
                title=docs[k]["title"],
                text=docs[k]["text"],
                source_url=docs[k].get("source_url"),
                score=s,
                rerank_score=docs[k].get("@search.rerankerScore"),
                parent_key=docs[k].get("parent_key"),
                topics=docs[k].get("topics") or [],
                effective_date=docs[k].get("effective_date"),
            )
            for k, s in rrf(rankings)[:top]
        ]


async def upload_corpus(
    endpoint: str,
    api_version: str,
    corpus_dir: Path,
    embedder: Embedder,
    move_alias: bool = False,
    credential: Any = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Create the versioned index + synonym map, upload chunks with vectors, optionally
    move the alias. The ingestion job calls this; the eval gate decides `move_alias`."""
    rest = _Rest(endpoint, api_version, credential, transport)
    version = (corpus_dir / "LATEST").read_text().strip()
    target = corpus_dir / version
    synonyms = (target / "synonyms.txt").read_text(encoding="utf-8")
    await rest.request(
        "PUT", f"/synonymmaps/{SYNONYM_MAP}", {"name": SYNONYM_MAP, "format": "solr", "synonyms": synonyms}
    )
    definition = json.loads((target / "index.json").read_text())
    await rest.request("PUT", f"/indexes/{definition['name']}", definition)
    chunks = [
        Chunk.model_validate_json(line)
        for line in (target / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    vectors = await embedder.embed([c.text for c in chunks])
    batch = [
        {"@search.action": "mergeOrUpload", **c.model_dump(), "text_vector": v}
        for c, v in zip(chunks, vectors, strict=False)
    ]
    for i in range(0, len(batch), 100):
        await rest.request("POST", f"/indexes/{definition['name']}/docs/index", {"value": batch[i : i + 100]})
    if move_alias:
        await rest.request("PUT", f"/aliases/{ALIAS}", {"name": ALIAS, "indexes": [index_name(version)]})
    return str(definition["name"])
