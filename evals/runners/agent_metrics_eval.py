"""Agent metrics over real runs of this service (offline, scripted models), using agent_metrics.

    uv run python -m evals.runners.agent_metrics_eval                    # 60 questions x 3, print
    uv run python -m evals.runners.agent_metrics_eval --report           # + docs/agent-metrics-report.md
    uv run python -m evals.runners.agent_metrics_eval --questions 20 --k 2 --gate   # CI gate

Three workflows, each run k times per task so pass@k and pass^k can be compared:
  ask              golden-set questions through POST /ask (real SSE stream, exact cache off).
                   End state: verified, cites sources, every source from the question's country.
  case             simulated shipments through the case graph with the research agent, driven
                   through H1 to H4 by two different people. End state: a signed record whose
                   outcome is the rules engine's, approved by A and signed off by B.
  research_agent   the tool-using agent on its own, expected tool search_regulations with its
                   JSON schema. Plus scripted fault runs (loop, bad arguments then recovery,
                   model outage) so reliability metrics see real failures.

Latency here is pipeline overhead with scripted models, not model latency; production numbers
come from /ops/agent-metrics and Application Insights. User signals (rephrase, abandonment,
return) need real users and are reported only there.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

os.environ.setdefault("GHIDHA_USE_FAKES", "true")
os.environ.setdefault("GHIDHA_AUTH_DISABLED", "true")
os.environ["GHIDHA_EXACT_CACHE_ENABLED"] = "false"  # every trial runs the full pipeline
os.environ["GHIDHA_RATE_LIMIT_PER_MINUTE"] = "100000"  # one evaluator, many requests
os.environ["GHIDHA_RATE_LIMIT_BURST"] = "100000"
os.environ["GHIDHA_TOKEN_LIMIT_DAILY"] = "1000000000"  # and many tokens: limits are for people
os.environ["GHIDHA_TOKEN_LIMIT_MONTHLY"] = "10000000000"

from agent_metrics import ExpectedCall, Run, ToolCall, outcome, regression, report, trajectory

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "evals/datasets/rag_golden_dataset_1000.jsonl"
COUNTRY = {"UAE": "AE", "Saudi Arabia": "SA", "Qatar": "QA", "Kuwait": "KW", "Oman": "OM", "Bahrain": "BH"}
FAULTS = [
    "none",
    "warm_excursion",
    "severe_excursion",
    "logger_gap",
    "sensor_fault",
    "short_shelf_life",
    "expired",
]

# CI gate: what must hold on every change (offline; deterministic).
GATES = {
    "ask end-state pass rate": ("ask", "outcome.end_state_pass_rate", ">=", 0.85),
    "ask groundedness": ("ask", "outcome.groundedness", ">=", 0.95),
    "unsupported success-claim rate": ("all", "outcome.unsupported_success.rate", "<=", 0.05),
    "case end-state pass rate": ("case", "outcome.end_state_pass_rate", ">=", 0.95),
    "case pass^k": ("case", "trajectory.pass_hat_k", ">=", 0.95),
    "research agent right-tool recall": ("research_agent", "tool.right_tool_recall", ">=", 0.95),
    "research agent valid arguments": ("research_agent", "tool.valid_args_rate", ">=", 0.95),
    "loops in normal runs": ("normal", "trajectory.reliability.loops", "<=", 0),
}


def sample_questions(n: int) -> list[dict[str, Any]]:
    """n questions spread evenly over the set: covers all four question types and six countries.

    Index i * len / n, so a smaller sample is a subset of a larger one whenever it divides it
    (CI's 30 questions are inside the committed run's 60) and per-task comparison has overlap."""
    rows = [json.loads(x) for x in DATASET.read_text(encoding="utf-8").splitlines() if x.strip()]
    n = min(n, len(rows))
    return [rows[i * len(rows) // n] for i in range(n)]


def ask_success(rec: dict[str, Any], countries: list[str]) -> bool:
    cited = (rec.get("verdict") or {}).get("cited") or []
    allowed = {COUNTRY[c] for c in countries}
    return (
        rec.get("outcome") == "answered"
        and bool((rec.get("verdict") or {}).get("passed"))
        and bool(cited)
        and all(k.split("-", 1)[0] in allowed for k in cited if "-PROFILE:" in k)
    )


def run_ask(questions: list[dict[str, Any]], k: int) -> list[Run]:
    from fastapi.testclient import TestClient
    from ghidha_api.agent_metrics_view import ask_run
    from ghidha_api.main import create_app

    runs: list[Run] = []
    with TestClient(create_app()) as client:
        store = client.app.state.store  # type: ignore[attr-defined]
        for row in questions:
            for trial in range(k):
                before = set(store.answers)
                r = client.post(
                    "/ask", json={"question": row["question"], "session_id": f"{row['id']}-{trial}"}
                )
                if r.status_code != 200:
                    raise RuntimeError(f"/ask returned {r.status_code}: {r.text[:200]}")
                (rid,) = set(store.answers) - before
                rec = store.answers[rid]
                run = ask_run(rec, success=ask_success(rec, row["jurisdiction"]))
                run.task_id = row["id"]
                run.workflow = "ask"
                runs.append(run)
    return runs


async def run_cases(k: int, products: int) -> list[Run]:
    from ghidha_agents.case_graph import CaseDeps, build_case_graph
    from ghidha_agents.guardrails import GuardrailPipeline
    from ghidha_agents.harness import AgentHarness
    from ghidha_agents.tools import ToolRegistry
    from ghidha_domain.rules_engine import CATALOG, simulate
    from ghidha_ports.fakes import FakeChatModel, FakePromptShield
    from ghidha_rag.rerank import LexicalReranker
    from ghidha_rag.retrieval import LocalRetriever, RetrievalPipeline
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    pipeline = RetrievalPipeline(LocalRetriever.from_corpus_dir(ROOT / "corpus"), LexicalReranker())
    resume = {
        "H1": {"corrections": {}, "by": "officer@example.com"},
        "H2": {"files": [], "by": "officer@example.com"},
        "H3": {"action": "approve", "by": "officer@example.com"},
        "H4": {"action": "confirm", "by": "senior@example.com"},
    }
    runs: list[Run] = []
    for product in list(CATALOG)[:products]:
        for fault in FAULTS:
            for trial in range(k):
                models = {"fast": FakeChatModel("fast"), "strong": FakeChatModel("strong")}
                tools = ToolRegistry(pipeline)
                deps = CaseDeps(
                    models=models,
                    tools=tools,
                    research_agent=True,
                    harness=AgentHarness(models, tools, GuardrailPipeline(FakePromptShield())),
                )
                graph = build_case_graph(deps, InMemorySaver())
                ship, _ = simulate(product, "SA", fault, 11 + trial)  # type: ignore[arg-type]
                csv = "timestamp,temp_c\n" + "\n".join(
                    f"{r.at.isoformat()},{'' if r.temp_c is None else r.temp_c}" for r in ship.readings
                )
                files = [
                    {"name": "log.csv", "kind": "logger_csv", "text": csv},
                    {
                        "name": "m.txt",
                        "kind": "manifest",
                        "text": f"product: {product}\njurisdiction: SA\n"
                        f"production_date: {ship.production_date}\n"
                        f"expiry_date: {ship.expiry_date}\narrival_date: {ship.arrival_date}",
                    },
                ] + [
                    {"name": d, "kind": d, "text": f"{d} issued by the exporting authority, ref 1"}
                    for d in CATALOG[product].required_evidence
                    if d.endswith("certificate")
                ]
                cfg = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 40}
                start = time.perf_counter()
                await graph.ainvoke({"case_id": "eval", "tenant_id": "t", "files": files}, cfg)
                rules_outcome = None
                for _ in range(6):  # at most one pass through H1 to H4 (+ H4 send-back never used)
                    snap = await graph.aget_state(cfg)
                    rules_outcome = (snap.values.get("assessment") or {}).get("outcome", rules_outcome)
                    pending = next((i.value for t in snap.tasks for i in t.interrupts), None)
                    if not pending:
                        break
                    await graph.ainvoke(Command(resume=resume[pending["checkpoint"]]), cfg)
                e2e = (time.perf_counter() - start) * 1000
                values = (await graph.aget_state(cfg)).values
                final = values.get("final") or {}
                expected = {"outcome": rules_outcome, "approved_by": "officer@example.com"}
                if final.get("signed_off_by") is not None:
                    expected["signed_off_by"] = "senior@example.com"
                verdicts = values.get("verdicts") or []
                memo = final.get("memo") or {}
                runs.append(
                    Run(
                        task_id=f"{product}:{fault}",
                        workflow="case",
                        e2e_ms=e2e,
                        success=bool(final.get("audit_hash")) and outcome.end_state_pass(expected, final),
                        claimed_success=bool(verdicts and verdicts[-1].get("passed")) or bool(final),
                        tool_calls=[ToolCall(c.tool, c.args, c.ok, c.error) for c in tools.calls],
                        steps=len(values.get("trace", [])),
                        tokens=int((values.get("budget") or {}).get("tokens", 0)),
                        claims_total=len(memo.get("points", [])),
                        claims_supported=sum(1 for p in memo.get("points", []) if p.get("citations")),
                        escalated=bool(final.get("signed_off_by")),
                    )
                )
    return runs


def _step(action: str, tool: str | None = None, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "thought": "t",
        "action": action,
        "tool": tool,
        "args_json": json.dumps(args) if args is not None else None,
        "final_json": None,
    }


async def run_research(k: int) -> tuple[list[Run], list[Run], dict[str, Any]]:
    from ghidha_agents.case_graph import RESEARCH_SPEC
    from ghidha_agents.guardrails import GuardrailPipeline
    from ghidha_agents.harness import AgentHarness
    from ghidha_agents.tools import ToolRegistry
    from ghidha_ports.fakes import FakeChatModel, FakePromptShield
    from ghidha_rag.rerank import LexicalReranker
    from ghidha_rag.retrieval import LocalRetriever, RetrievalPipeline

    pipeline = RetrievalPipeline(LocalRetriever.from_corpus_dir(ROOT / "corpus"), LexicalReranker())
    schema = {s["name"]: s["parameters"] for s in ToolRegistry(pipeline).specs("regulation")}
    expected = [ExpectedCall("search_regulations", schema["search_regulations"])]

    async def one(
        task: str, juris: str, script: list[dict[str, Any]] | None, fail: bool = False
    ) -> tuple[Run, Any]:
        models = {
            "fast": FakeChatModel("fast", script=script, fail_on={"*"} if fail else None),
            "strong": FakeChatModel("strong", script=script, fail_on={"*"} if fail else None),
        }
        tools = ToolRegistry(pipeline)
        harness = AgentHarness(models, tools, GuardrailPipeline(FakePromptShield()))
        start = time.perf_counter()
        r = await harness.run(RESEARCH_SPEC, f"{task}\nJURISDICTION: {juris}", context={"tenant_id": "t"})
        calls = [
            ToolCall(s.tool or "", s.args or {}, s.ok, None if s.ok else error_kind(s.note))
            for s in r.steps
            if s.action == "call_tool" and s.tool
        ]
        keys = [s.citation_key for s in r.final.selected] if r.final is not None else []  # type: ignore[attr-defined]
        ok = (
            r.stop_reason == "final"
            and bool(keys)
            and all(x in r.observed_keys and x.startswith(f"{juris}-") for x in keys)
        )
        run = Run(
            task_id=f"{task}:{juris}",
            workflow="research_agent",
            e2e_ms=(time.perf_counter() - start) * 1000,
            success=ok,
            claimed_success=bool(keys),  # an empty selection is "found nothing", not a claim
            tool_calls=calls,
            steps=len(r.steps),
            tokens=r.tokens,
        )
        return run, trajectory.tool_call_correctness(calls, expected)

    normal: list[Run] = []
    correctness = []
    for task in ["chilled dairy import requirements", "frozen meat temperature limits", "halal certificate"]:
        for juris in ["AE", "SA", "QA", "KW"]:
            for _ in range(k):
                run, corr = await one(task, juris, None)
                normal.append(run)
                correctness.append(corr)
    search = {"query": "halal", "jurisdictions": ["KW"]}
    faults = [
        (await one("loop", "KW", [_step("call_tool", "search_regulations", search)] * 4))[0],
        (await one("bad args", "KW", [_step("call_tool", "search_regulations", {"jurisdictions": "KW"})]))[0],
        (await one("outage", "KW", None, fail=True))[0],
    ]
    for r in faults:
        r.workflow = "research_agent:faults"

    def avg(key: str) -> float | None:
        vals = [c[key] for c in correctness if c[key] is not None]
        return sum(vals) / len(vals) if vals else None

    tool = {
        key: avg(key)
        for key in ("right_tool_precision", "right_tool_recall", "valid_args_rate", "order_score")
    }
    tool["exact_sequence_rate"] = sum(c["exact_sequence"] for c in correctness) / len(correctness)
    return normal, faults, tool


def error_kind(note: str | None) -> str:
    """Harness notes to the error kinds agent_metrics counts."""
    text = (note or "").lower()
    if "bad arguments" in text or "validation" in text:
        return "schema"
    if "loop" in text or "already called" in text:
        return "loop"
    if "timeout" in text or "timed out" in text:
        return "timeout"
    return "error"


def lookup(d: dict[str, Any], path: str) -> Any:
    for part in path.split("."):
        d = d[part] if isinstance(d, dict) else None  # type: ignore[assignment]
    return d


TRACKED_GROUPS = ("ask", "case", "research_agent")


def previous_tasks(evidence_dir: Path) -> tuple[str | None, dict[str, dict[str, bool]]]:
    """Per-task outcomes of the newest committed run that recorded them."""
    for path in sorted(evidence_dir.glob("*-agent-metrics.json"), reverse=True):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("tasks"):
            return path.name, data["tasks"]
    return None, {}


def task_regressions(
    previous: dict[str, dict[str, bool]], current: dict[str, dict[str, bool]]
) -> dict[str, dict[str, Any]]:
    """Per group: tasks that passed every trial last time and now fail one (shared tasks only).

    The group gates are averages with headroom (Ask end state >= 0.85), so a task can start
    failing without moving them. This names it."""
    return {
        g: {
            "shared": len(set(previous.get(g, {})) & set(current.get(g, {}))),
            "newly_failing": regression.newly_failing(previous.get(g, {}), current.get(g, {})),
            "newly_passing": regression.newly_passing(previous.get(g, {}), current.get(g, {})),
        }
        for g in TRACKED_GROUPS
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", type=int, default=60)
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--products", type=int, default=3)
    ap.add_argument("--report", action="store_true", help="write docs/agent-metrics-report.md and evidence")
    ap.add_argument("--gate", action="store_true", help="exit 1 if a gate in GATES fails")
    args = ap.parse_args()

    t0 = time.perf_counter()
    ask = run_ask(sample_questions(args.questions), args.k)
    cases = asyncio.run(run_cases(args.k, args.products))
    research, faults, tool = asyncio.run(run_research(args.k))
    groups = {
        "all": ask + cases + research + faults,
        "normal": ask + cases + research,
        "ask": ask,
        "case": cases,
        "research_agent": research,
        "research_agent:faults": faults,
    }
    summaries = {name: report.summarize(runs, k=args.k) for name, runs in groups.items()}
    summaries["research_agent"]["tool"] = tool

    results = []
    for name, (group, path, op, limit) in GATES.items():
        value = lookup(summaries[group], path)
        ok = value is not None and (value >= limit if op == ">=" else value <= limit)
        results.append({"gate": name, "value": value, "limit": f"{op} {limit}", "ok": ok})

    tasks = {g: regression.task_outcomes(groups[g]) for g in TRACKED_GROUPS}
    base_name, base_tasks = previous_tasks(ROOT / "evals/evidence")
    regressions = task_regressions(base_tasks, tasks)
    newly = sum(len(r["newly_failing"]) for r in regressions.values())
    results.append(
        {
            "gate": "previously passing tasks now failing",
            "value": newly if base_name else "n/a (no per-task baseline)",
            "limit": "<= 0",
            "ok": newly == 0,
        }
    )

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    evidence = {
        "generated": stamp,
        "seconds": round(time.perf_counter() - t0, 1),
        "config": vars(args),
        "summaries": summaries,
        "gates": results,
        "tasks": tasks,
        "task_regressions": {"baseline": base_name, **regressions},
    }
    out = ROOT / "evals/results" / f"{stamp}-agent-metrics.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(evidence, indent=1, default=str), encoding="utf-8")
    for r in results:
        print(f"{'PASS' if r['ok'] else 'FAIL'}  {r['gate']}: {r['value']} ({r['limit']})")
    if args.report:
        (ROOT / "evals/evidence" / f"{stamp}-agent-metrics.json").write_text(out.read_text(encoding="utf-8"))
        (ROOT / "docs/agent-metrics-report.md").write_text(render(evidence), encoding="utf-8")
        print("wrote docs/agent-metrics-report.md")
    return 1 if args.gate and not all(r["ok"] for r in results) else 0


def render(ev: dict[str, Any]) -> str:
    s, cfg = ev["summaries"], ev["config"]
    t = s["research_agent"]["tool"]
    rel = s["research_agent:faults"]["trajectory"]["reliability"]
    lines = [
        "# Agent metrics report",
        "",
        f"Generated {ev['generated']} by `evals/runners/agent_metrics_eval.py` with the reusable "
        "[agent_metrics](../packages/metrics/README.md) package. Offline: scripted models, real "
        f"graphs, retrieval, verification and rules engine. {cfg['questions']} golden questions, "
        f"{cfg['products']} products x 7 shipment faults, 12 research tasks; every task run "
        f"{cfg['k']} times. Committed evidence: `evals/evidence/{ev['generated']}-agent-metrics.json`.",
        "",
        "Latency below is pipeline overhead with scripted models, not model latency. Production "
        "numbers (real models, real users) come from `GET /ops/agent-metrics` and Application "
        "Insights; user signals (rephrase, abandonment, 7-day return) exist only there.",
        "",
        "## Gates (CI)",
        "",
        "| Gate | Value | Limit | |",
        "|---|---|---|---|",
    ]
    for g in ev["gates"]:
        v = g["value"]
        lines.append(
            f"| {g['gate']} | {v:.3f} | {g['limit']} | {'pass' if g['ok'] else 'FAIL'} |"
            if isinstance(v, float)
            else f"| {g['gate']} | {v} | {g['limit']} | {'pass' if g['ok'] else 'FAIL'} |"
        )
    tr = ev.get("task_regressions", {})
    if tr.get("baseline"):
        lines += [
            "",
            f"Per task against `{tr['baseline']}`: the group gates are averages with headroom, so a task "
            "can start failing without moving them. This table names those tasks.",
            "",
            "| Group | Shared tasks | Newly failing | Newly passing |",
            "|---|---|---|---|",
        ]
        for g in TRACKED_GROUPS:
            r = tr.get(g, {})
            fail = ", ".join(r.get("newly_failing", [])) or "none"
            lines.append(f"| {g} | {r.get('shared', 0)} | {fail} | {len(r.get('newly_passing', []))} |")
    lines += [
        "",
        report.to_markdown(s["ask"], "Ask (streamed answers)"),
        report.to_markdown(s["case"], "Case (H1 to H4)"),
    ]
    lines += [
        report.to_markdown(s["research_agent"], "Research agent (tool use)"),
        "Tool-call correctness against `search_regulations` and its JSON schema:",
        "",
        "| Right tool precision | Right tool recall | Valid arguments | Order score | Exact sequence |",
        "|---|---|---|---|---|",
        "| "
        + " | ".join(
            f"{t[x]:.3f}"
            for x in (
                "right_tool_precision",
                "right_tool_recall",
                "valid_args_rate",
                "order_score",
                "exact_sequence_rate",
            )
        )
        + " |",
        "",
        "## Fault injection (scripted research-agent runs)",
        "",
        "A loop of identical calls, arguments of the wrong type, and a full model outage. The "
        "harness stops the loop after one execution, rejects the bad arguments and stops cleanly "
        "on the outage; the metrics see it:",
        "",
        f"- tool calls {rel['calls']}, redundant-call rate {rel['redundant_rate']}, loops {rel['loops']}, "
        f"error rate {rel['error_rate']}, schema errors {rel['schema_error_rate']}",
        f"- end-state pass rate {s['research_agent:faults']['outcome']['end_state_pass_rate']}; "
        f"success claimed {s['research_agent:faults']['outcome']['unsupported_success']['claimed']} times "
        "(none of these runs pretends to have succeeded)",
        "",
        "## Reading pass@k against pass^k",
        "",
        "pass@k asks whether the agent *can* finish a task in k tries; pass^k asks whether it finishes "
        "it *every* time. With scripted models every trial is identical, so the two match here; with "
        "real models the gap between them is the reliability problem to watch.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
