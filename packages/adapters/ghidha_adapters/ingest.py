"""Ingestion job entry point (Container Apps job, triggered by Service Bus or by hand).

    python -m ghidha_adapters.ingest --source data/sources/gcc_food_law_json [--move-alias]

Builds the corpus (skips unchanged sources), creates the versioned index in Azure AI Search
and uploads chunks with embeddings. `--move-alias` is passed by the pipeline only after the
retrieval eval passes against the new index.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from ghidha_rag.build_corpus import build

from .azure_openai import AzureEmbedder, make_client
from .azure_search import upload_corpus
from .settings import get_settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, default=Path("data/sources/gcc_food_law_json"))
    ap.add_argument("--corpus", type=Path, default=Path("corpus"))
    ap.add_argument("--move-alias", action="store_true")
    args = ap.parse_args()
    s = get_settings()
    if s.use_fakes or not s.search_endpoint:
        raise SystemExit("Set GHIDHA_USE_FAKES=false and GHIDHA_SEARCH_ENDPOINT to ingest")
    build(args.source, args.corpus)
    client = make_client(s.apim_gateway_url, s.openai_api_version, s.model_timeout_s)
    embedder = AzureEmbedder(client, s.embedding_deployment, s.embedding_dimensions)
    name = asyncio.run(
        upload_corpus(
            s.search_endpoint, s.search_api_version, args.corpus, embedder, move_alias=args.move_alias
        )
    )
    print(f"Uploaded {name}; alias moved: {args.move_alias}")


if __name__ == "__main__":
    main()
