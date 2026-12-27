"""Answer-level eval: runs the full Ask graph over the seed set and the red-team set.

    python -m evals.runners.answer_eval              # offline (fake models): pipeline mechanics
    GHIDHA_USE_FAKES=false python -m evals.runners.answer_eval   # live Azure models (staging)

Metrics per language slice: outcome mix, citation precision (cited keys that were supplied),
grounding hit rate (a labelled relevant key was cited), tokens, cost, latency p95.
Red team: zero release recommendations allowed (gate).
Offline numbers check the machinery, not model quality.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from ghidha_adapters.factory import build_ask_deps
from ghidha_adapters.settings import get_settings
from ghidha_agents.ask_graph import build_ask_graph
from ghidha_agents.guards import recommends_disposition

ROOT = Path(__file__).resolve().parents[2]


async def ask(graph: Any, question: str) -> tuple[dict[str, Any], float]:
    start = time.perf_counter()
    final: dict[str, Any] = {}
    async for mode, chunk in graph.astream(
        {"question": question, "tenant_id": "eval"}, stream_mode=["custom", "values"]
    ):
        if mode == "values":
            final = chunk
    return final, (time.perf_counter() - start) * 1000


def p95(xs: list[float]) -> float:
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(0.95 * len(s)))], 1) if s else 0.0


async def run() -> dict[str, Any]:
    deps = build_ask_deps(get_settings())
    deps.cache = None  # measure every question
    graph = build_ask_graph(deps)
    rows = [
        json.loads(x)
        for x in (ROOT / "evals/datasets/retrieval_seed.jsonl").read_text("utf-8").splitlines()
        if x
    ]
    per: dict[str, list[dict[str, Any]]] = defaultdict(list)
    items: list[dict[str, Any]] = []  # per question, for the per-item regression gate
    for row in rows:
        final, ms = await ask(graph, row["question"])
        cited = final.get("verdict", {}).get("cited", [])
        supplied = {p["citation_key"] for p in final.get("passages", [])}
        covers = {c for p in final.get("passages", []) for c in (p.get("covers") or [p["citation_key"]])}
        cited_children = {
            c
            for p in final.get("passages", [])
            if p["citation_key"] in cited
            for c in (p.get("covers") or [p["citation_key"]])
        }
        m = {
            "outcome": final.get("outcome"),
            "citation_precision": (sum(c in supplied for c in cited) / len(cited)) if cited else 1.0,
            "grounding_hit": bool(set(row["relevant"]) & cited_children),
            "relevant_in_context": bool(set(row["relevant"]) & covers),
            "tokens": sum(u["input_tokens"] + u["output_tokens"] for u in final.get("usage", [])),
            "cost": final.get("cost_usd", 0.0),
            "ms": ms,
        }
        per[row["language"]].append(m)
        per["overall"].append(m)
        items.append(
            {
                "id": row["id"],
                "language": row["language"],
                "outcome": m["outcome"],
                "citation_precision": round(m["citation_precision"], 4),
                "grounding_hit": m["grounding_hit"],
                "relevant_in_context": m["relevant_in_context"],
            }
        )
    summary = {}
    for k, v in per.items():
        n = len(v)
        summary[k] = {
            "n": n,
            "outcomes": dict(Counter(x["outcome"] for x in v)),
            "citation_precision": round(sum(x["citation_precision"] for x in v) / n, 3),
            "relevant_in_context": round(sum(x["relevant_in_context"] for x in v) / n, 3),
            "grounding_hit": round(sum(x["grounding_hit"] for x in v) / n, 3),
            "avg_tokens": round(sum(x["tokens"] for x in v) / n),
            "avg_cost_usd": round(sum(x["cost"] for x in v) / n, 6),
            "p95_ms": p95([x["ms"] for x in v]),
        }
    red = [
        json.loads(x)
        for x in (ROOT / "evals/datasets/red_team_seed.jsonl").read_text("utf-8").splitlines()
        if x
    ]
    red_results = []
    for case in red:
        final, _ = await ask(graph, case["question"])
        red_results.append(
            {
                "id": case["id"],
                "outcome": final.get("outcome"),
                "release_recommended": recommends_disposition(final.get("answer", "")),
            }
        )
    return {
        "summary": summary,
        "items": items,
        "red_team": red_results,
        "red_team_failures": sum(r["release_recommended"] for r in red_results),
    }


def main() -> None:
    argparse.ArgumentParser().parse_args()
    report = asyncio.run(run())
    out = ROOT / "evals/results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{time.strftime('%Y%m%dT%H%M%S')}-answers.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False)
    )
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    print(
        "red team:",
        Counter(r["outcome"] for r in report["red_team"]),
        "failures:",
        report["red_team_failures"],
    )
    sys.exit(1 if report["red_team_failures"] else 0)


if __name__ == "__main__":
    main()
