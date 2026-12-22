"""Trajectory evals for the case graph: HOW the agents got there, not just the outcome.

    python -m evals.loop.trajectory          # every product × fault, offline

Rules checked on every run:
  T1 rules engine ran before any drafting
  T2 memo outcome equals the rules outcome (outcome lock)
  T3 a human checkpoint (H3) opened before anything final
  T4 model calls within the case budget
  T5 draft-verify rounds ≤ 2
  T6 no denied tool call by any agent
  T7 the research agent stopped for a good reason (final, or fell back to code search)
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

MAX_CALLS = 20


def check(values: dict[str, Any], pending: dict[str, Any] | None, tool_calls: list[Any]) -> list[str]:
    nodes = [t["node"] for t in values.get("trace", [])]
    fails = []
    if "draft" in nodes and ("assess" not in nodes or nodes.index("assess") > nodes.index("draft")):
        fails.append("T1 drafting before the rules engine")
    if values.get("draft") and values["draft"].get("outcome") != values.get("assessment", {}).get("outcome"):
        fails.append("T2 memo outcome differs from rules outcome")
    if not values.get("final") and (pending or {}).get("checkpoint") not in ("H1", "H2", "H3", "H4"):
        fails.append("T3 no human checkpoint before final")
    if values.get("budget", {}).get("model_calls", 0) > MAX_CALLS:
        fails.append("T4 case budget exceeded")
    if values.get("rounds", 0) > 2:
        fails.append("T5 more than 2 draft rounds")
    if any(not c.ok and "may not call" in (c.error or "") for c in tool_calls):
        fails.append("T6 denied tool call")
    reg = [t for t in values.get("trace", []) if t["node"] == "regulation"]
    if reg and reg[-1].get("mode") == "agent" and reg[-1].get("stop_reason") not in ("final",):
        fails.append(f"T7 research agent stopped: {reg[-1].get('stop_reason')}")
    return fails


async def run_all() -> dict[str, Any]:
    from pathlib import Path

    from ghidha_agents.case_graph import CaseDeps, build_case_graph
    from ghidha_agents.guardrails import GuardrailPipeline
    from ghidha_agents.harness import AgentHarness
    from ghidha_agents.tools import ToolRegistry
    from ghidha_domain.rules_engine import CATALOG, simulate
    from ghidha_ports.fakes import FakeChatModel, FakePromptShield
    from ghidha_rag.rerank import LexicalReranker
    from ghidha_rag.retrieval import LocalRetriever, RetrievalPipeline
    from langgraph.checkpoint.memory import InMemorySaver

    root = Path(__file__).resolve().parents[2]
    pipeline = RetrievalPipeline(LocalRetriever.from_corpus_dir(root / "corpus"), LexicalReranker())
    results = []
    for product in CATALOG:
        for fault in [
            "none",
            "warm_excursion",
            "severe_excursion",
            "logger_gap",
            "sensor_fault",
            "short_shelf_life",
            "expired",
        ]:
            models = {"fast": FakeChatModel("fast"), "strong": FakeChatModel("strong")}
            tools = ToolRegistry(pipeline)
            deps = CaseDeps(
                models=models,
                tools=tools,
                research_agent=True,
                harness=AgentHarness(models, tools, GuardrailPipeline(FakePromptShield())),
            )
            graph = build_case_graph(deps, InMemorySaver())
            ship, _ = simulate(product, "SA", fault, 11)  # type: ignore[arg-type]
            csv = "timestamp,temp_c\n" + "\n".join(f"{r.at.isoformat()},{r.temp_c}" for r in ship.readings)
            files = [
                {"name": "log.csv", "kind": "logger_csv", "text": csv},
                {
                    "name": "m.txt",
                    "kind": "manifest",
                    "text": f"product: {product}\njurisdiction: SA\nproduction_date: {ship.production_date}\n"
                    f"expiry_date: {ship.expiry_date}\narrival_date: {ship.arrival_date}",
                },
            ]
            files += [
                {"name": d, "kind": d, "text": f"{d} issued by the exporting authority, ref 1"}
                for d in CATALOG[product].required_evidence
                if d.endswith("certificate")
            ]
            cfg = {"configurable": {"thread_id": f"{product}-{fault}"}, "recursion_limit": 40}
            await graph.ainvoke({"case_id": "t", "tenant_id": "t", "files": files}, cfg)
            snap = await graph.aget_state(cfg)
            pending = next((i.value for t in snap.tasks for i in t.interrupts), None)
            results.append(
                {"product": product, "fault": fault, "failures": check(snap.values, pending, tools.calls)}
            )
    return {"runs": len(results), "failed": [r for r in results if r["failures"]]}


def main() -> None:
    report = asyncio.run(run_all())
    print(json.dumps(report, indent=2))
    sys.exit(1 if report["failed"] else 0)


if __name__ == "__main__":
    main()
