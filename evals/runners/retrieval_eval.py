"""Retrieval eval: recall@10, nDCG@10 and MRR per language slice, with a gate.

    python -m evals.runners.retrieval_eval                       # local BM25 baseline
    python -m evals.runners.retrieval_eval --backend azure       # Azure AI Search hybrid
    python -m evals.runners.retrieval_eval --gate plan           # 0.90 overall / 0.85 slice

Jurisdiction is detected from the question (as the Ask graph does), not taken from the label.
Results are written to evals/results/<timestamp>-retrieval.json for the eval history.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from ghidha_rag.glossary import detect_jurisdictions, expand_query
from ghidha_rag.rerank import LexicalReranker, PassThroughReranker
from ghidha_rag.retrieval import LocalRetriever, RetrievalPipeline

ROOT = Path(__file__).resolve().parents[2]
GATES = {
    "plan": {"overall": 0.90, "slice": 0.85},  # build plan: hybrid + rerank on Azure
    "baseline": {"overall": 0.80, "slice": 0.70},  # local BM25-only floor; catches regressions
}


def ndcg(ranked: list[str], relevant: set[str], k: int = 10) -> float:
    dcg = sum(1 / math.log2(i + 2) for i, key in enumerate(ranked[:k]) if key in relevant)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(k, len(relevant))))
    return dcg / ideal if ideal else 0.0


def mrr(ranked: list[str], relevant: set[str]) -> float:
    for i, key in enumerate(ranked):
        if key in relevant:
            return 1 / (i + 1)
    return 0.0


CONFIGS = {
    # name: (retriever mode, reranker, full pipeline?)
    "bm25": ("bm25", None, False),
    "vector": ("vector", None, False),
    "hybrid": ("hybrid", None, False),
    "hybrid+rerank": ("hybrid", "lexical", False),
    "pipeline": ("hybrid", "lexical", True),
}


async def run(dataset: Path, backend: str, config: str = "pipeline") -> dict[str, Any]:
    mode, reranker, full = CONFIGS[config]
    if backend == "azure":
        from ghidha_adapters.factory import build_retriever  # needs Azure settings

        retriever = build_retriever()
        reranker_obj: Any = PassThroughReranker()  # semantic ranker runs inside AI Search
    else:
        retriever = LocalRetriever.from_corpus_dir(ROOT / "corpus", mode=mode)
        reranker_obj = LexicalReranker() if reranker else PassThroughReranker()
    pipeline = RetrievalPipeline(retriever, reranker_obj, top_k=10)
    rows = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line]
    per: dict[str, list[dict[str, float]]] = defaultdict(list)
    misses = []
    items: list[dict[str, Any]] = []  # per question, so a gate can see single regressions
    for row in rows:
        q = row["question"]
        queries = [q, " ".join([q, *expand_query(q)])]
        juris = detect_jurisdictions(q)
        if full:
            res = await pipeline.run(queries, question=q, jurisdictions=juris)
            ranked = []
            for p in res.passages:  # a merged parent passage counts for every child it covers
                ranked.extend(p.covers or [p.citation_key])
        else:
            hits = await retriever.search(queries, jurisdictions=juris, top=50)
            if reranker:
                hits = await reranker_obj.rerank(q, hits)
            ranked = [h.citation_key for h in hits]
        rel = set(row["relevant"])
        m = {
            "recall@10": len(rel & set(ranked[:10])) / len(rel),
            "recall@3": len(rel & set(ranked[:3])) / len(rel),
            "ndcg@10": ndcg(ranked, rel),
            "mrr": mrr(ranked, rel),
        }
        per[row["language"]].append(m)
        per["overall"].append(m)
        first = next((i + 1 for i, key in enumerate(ranked) if key in rel), None)
        items.append(
            {
                "id": row["id"],
                "language": row["language"],
                "first_rank": first,
                **{k: round(v, 4) for k, v in m.items()},
            }
        )
        if m["recall@10"] < 1:
            misses.append({"id": row["id"], "question": q, "relevant": row["relevant"], "top5": ranked[:5]})
    summary = {
        s: {k: round(sum(x[k] for x in v) / len(v), 3) for k in v[0]} | {"n": len(v)} for s, v in per.items()
    }
    return {
        "backend": backend,
        "dataset": dataset.name,
        "corpus_version": retriever.corpus_version,
        "summary": summary,
        "misses": misses,
        "items": items,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=ROOT / "evals/datasets/retrieval_seed.jsonl")
    ap.add_argument("--backend", choices=["local", "azure"], default="local")
    ap.add_argument("--gate", choices=list(GATES), default="baseline")
    ap.add_argument("--config", choices=list(CONFIGS), default="pipeline")
    ap.add_argument("--ablation", action="store_true", help="run every config and print a table")
    args = ap.parse_args()
    if args.ablation:
        rows = []
        for name in CONFIGS:
            rep = asyncio.run(run(args.dataset, args.backend, name))
            o = rep["summary"]["overall"]
            rows.append(
                f"| {name} | {o['recall@3']:.3f} | {o['recall@10']:.3f} | {o['mrr']:.3f} | "
                f"{o['ndcg@10']:.3f} | {rep['summary']['ar']['mrr']:.3f} | "
                f"{rep['summary']['en']['mrr']:.3f} |"
            )
        print("| config | recall@3 | recall@10 | MRR | nDCG@10 | MRR ar | MRR en |")
        print("|---|---|---|---|---|---|---|")
        print("\n".join(rows))
        return
    report = asyncio.run(run(args.dataset, args.backend, args.config))
    out = ROOT / "evals/results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{time.strftime('%Y%m%dT%H%M%S')}-retrieval-{args.backend}-{args.config}.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    gate = GATES[args.gate]
    print(json.dumps(report["summary"], indent=2))
    failed = report["summary"]["overall"]["recall@10"] < gate["overall"] or any(
        v["recall@10"] < gate["slice"] for k, v in report["summary"].items() if k != "overall"
    )
    print(f"gate={args.gate} {'FAIL' if failed else 'PASS'}; misses={len(report['misses'])}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
