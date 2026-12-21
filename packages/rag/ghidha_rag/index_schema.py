"""Azure AI Search index definition for the legal corpus.

Returned as a REST-shaped dict so it can be written to JSON, diffed in PRs and created by
the ingestion job (`ghidha_adapters.search_index.ensure_index`). The index name carries the
corpus version; the alias `legal-corpus` moves only after the retrieval eval passes.
"""

from __future__ import annotations

from typing import Any

ALIAS = "legal-corpus"
SYNONYM_MAP = "ghidha-ar-en"


def index_name(corpus_version: str) -> str:
    return f"legal-corpus-{corpus_version.replace('.', '-')}"


def index_definition(corpus_version: str, dimensions: int = 3072) -> dict[str, Any]:
    def f(name: str, type_: str = "Edm.String", **kw: Any) -> dict[str, Any]:
        base = {
            "name": name,
            "type": type_,
            "searchable": False,
            "filterable": False,
            "retrievable": True,
            "sortable": False,
            "facetable": False,
        }
        base.update(kw)
        return base

    return {
        "name": index_name(corpus_version),
        "fields": [
            f("id", key=True, filterable=True),
            f("citation_key", filterable=True),
            f("parent_key", filterable=True),
            f("jurisdiction", filterable=True, facetable=True),
            f("instrument", searchable=True, analyzer="en.microsoft"),
            f("section", filterable=True, facetable=True),
            f("title", searchable=True, analyzer="en.microsoft"),
            # Display text as published, searched with the Arabic analyzer.
            f("text", searchable=True, analyzer="ar.microsoft", synonymMaps=[SYNONYM_MAP]),
            # Normalised match field (alef/ya/ta marbuta folded, digits ASCII).
            f(
                "match_text",
                searchable=True,
                retrievable=False,
                analyzer="standard.lucene",
                synonymMaps=[SYNONYM_MAP],
            ),
            f("language", filterable=True, facetable=True),
            f("topics", "Collection(Edm.String)", filterable=True, facetable=True),
            f("effective_date", filterable=True, sortable=True),
            f("source_url"),
            f("source_file", filterable=True),
            f("corpus_version", filterable=True),
            f("confidence", filterable=True),
            f("visibility", "Collection(Edm.String)", filterable=True, retrievable=False),
            {
                "name": "text_vector",
                "type": "Collection(Edm.Single)",
                "searchable": True,
                "retrievable": False,
                "dimensions": dimensions,
                "vectorSearchProfile": "hnsw-profile",
            },
        ],
        "vectorSearch": {
            "algorithms": [
                {
                    "name": "hnsw",
                    "kind": "hnsw",
                    "hnswParameters": {"metric": "cosine", "m": 4, "efConstruction": 400, "efSearch": 500},
                }
            ],
            "profiles": [{"name": "hnsw-profile", "algorithm": "hnsw"}],
        },
        "semantic": {
            "defaultConfiguration": "legal-semantic",
            "configurations": [
                {
                    "name": "legal-semantic",
                    "prioritizedFields": {
                        "titleField": {"fieldName": "title"},
                        "prioritizedContentFields": [{"fieldName": "text"}],
                        "prioritizedKeywordsFields": [{"fieldName": "topics"}],
                    },
                }
            ],
        },
    }
