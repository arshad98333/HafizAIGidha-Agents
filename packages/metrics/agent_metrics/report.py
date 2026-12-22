"""All metrics for a set of runs in one dictionary, and a Markdown rendering of it."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from . import economics, latency, outcome, trajectory
from .models import Run


def summarize(runs: list[Run], *, k: int = 3) -> dict[str, Any]:
    ttfts = [latency.ttft(r.events) for r in runs if r.events]
    itls = [latency.itl(r.events) for r in runs if r.events]
    content = [t["first_content_ms"] for t in ttfts if t["first_content_ms"] is not None]
    first = [t["first_event_ms"] for t in ttfts if t["first_event_ms"] is not None]
    gaps = [t["filler_gap_ms"] for t in ttfts if t["filler_gap_ms"] is not None]
    itl_p50 = [i["p50_ms"] for i in itls if i["p50_ms"] is not None]
    itl_p95 = [i["p95_ms"] for i in itls if i["p95_ms"] is not None]

    ctx = [
        trajectory.context_utilization(r.context_tokens, r.context_limit)
        for r in runs
        if r.context_tokens is not None and r.context_limit
    ]
    by_task: dict[str, list[bool]] = defaultdict(list)
    for r in runs:
        if r.success is not None:
            by_task[r.task_id].append(r.success)
    eligible = {t: v for t, v in by_task.items() if len(v) >= k}
    successes = sum(1 for r in runs if r.success)
    claims = sum(r.claims_total for r in runs)

    def mean(xs: list[float]) -> float | None:
        return sum(xs) / len(xs) if xs else None

    return {
        "runs": len(runs),
        "tasks": len({r.task_id for r in runs}),
        "latency": {
            "ttft_first_content_ms": economics.distribution(content),
            "ttft_first_event_ms": economics.distribution(first),
            "filler_gap_ms": economics.distribution(gaps),
            "itl_p50_ms": mean(itl_p50),
            "itl_p95_ms": mean(itl_p95),
            "stalls": sum(int(i["stalls"] or 0) for i in itls),
            "e2e_by_workflow": latency.e2e_by_workflow((r.workflow, r.e2e_ms) for r in runs),
        },
        "outcome": {
            "end_state_pass_rate": outcome.rate(r.success for r in runs),
            "groundedness": sum(r.claims_supported for r in runs) / claims if claims else None,
            "unsupported_success": outcome.unsupported_success_rate(
                (r.claimed_success, r.success) for r in runs
            ),
        },
        "trajectory": {
            "reliability": trajectory.reliability_across(r.tool_calls for r in runs),
            "context_utilization_max": max((c["ratio"] for c in ctx), default=None),
            "context_warnings": sum(c["level"] != "ok" for c in ctx),
            "k": k,
            "pass_at_k": mean([trajectory.pass_at_k(len(v), sum(v), k) for v in eligible.values()]),
            "pass_hat_k": mean([trajectory.pass_hat_k(len(v), sum(v), k) for v in eligible.values()]),
            "tasks_with_k_trials": len(eligible),
        },
        "economics": {
            "cost_per_success_usd": (
                economics.cost_per_success(
                    (r.cost_usd or 0.0 for r in runs), successes, sum(r.overhead_cost_usd for r in runs)
                )
                if any(r.cost_usd is not None for r in runs)
                else None
            ),
            "steps_per_task": economics.distribution([float(r.steps) for r in runs]),
            "tokens_per_task": economics.distribution([float(r.tokens) for r in runs]),
            "escalation_rate": economics.escalation_rate(r.escalated for r in runs),
        },
    }


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.3f}" if abs(v) < 10 else f"{v:,.1f}"
    return str(v)


def to_markdown(s: dict[str, Any], title: str = "Agent metrics") -> str:
    lat, out, tra, eco = s["latency"], s["outcome"], s["trajectory"], s["economics"]
    rel = tra["reliability"]
    rows = [
        (
            "Streaming and latency",
            "TTFT, first content token p50 / p95 (ms)",
            f"{_fmt(lat['ttft_first_content_ms']['p50'])} / {_fmt(lat['ttft_first_content_ms']['p95'])}",
        ),
        ("", "First event (status, filler) p50 (ms)", _fmt(lat["ttft_first_event_ms"]["p50"])),
        ("", "Filler gap p95 (ms)", _fmt(lat["filler_gap_ms"]["p95"])),
        ("", "Inter-token latency p50 / p95 (ms)", f"{_fmt(lat['itl_p50_ms'])} / {_fmt(lat['itl_p95_ms'])}"),
        ("", "Stream stalls (> 500 ms)", _fmt(lat["stalls"])),
        ("Outcome and grounding", "End-state pass rate", _fmt(out["end_state_pass_rate"])),
        ("", "Groundedness (claims backed by supplied sources)", _fmt(out["groundedness"])),
        ("", "Unsupported success-claim rate", _fmt(out["unsupported_success"]["rate"])),
        (
            "Trajectory and reliability",
            "Tool calls / error rate / recovery rate",
            f"{rel['calls']} / {_fmt(rel['error_rate'])} / {_fmt(rel['recovery_rate'])}",
        ),
        ("", "Redundant-call rate / loops", f"{_fmt(rel['redundant_rate'])} / {rel['loops']}"),
        (
            "",
            "Context utilisation max / warnings",
            f"{_fmt(tra['context_utilization_max'])} / {tra['context_warnings']}",
        ),
        (
            "",
            f"pass@{tra['k']} vs pass^{tra['k']} ({tra['tasks_with_k_trials']} tasks)",
            f"{_fmt(tra['pass_at_k'])} vs {_fmt(tra['pass_hat_k'])}",
        ),
        ("Economics", "Cost per successful task (USD)", _fmt(eco["cost_per_success_usd"])),
        (
            "",
            "Steps per task mean / p95",
            f"{_fmt(eco['steps_per_task']['mean'])} / {_fmt(eco['steps_per_task']['p95'])}",
        ),
        (
            "",
            "Tokens per task mean / p95",
            f"{_fmt(eco['tokens_per_task']['mean'])} / {_fmt(eco['tokens_per_task']['p95'])}",
        ),
        ("", "Escalation rate", _fmt(eco["escalation_rate"])),
    ]
    lines = [
        f"## {title}",
        "",
        f"{s['runs']} runs over {s['tasks']} tasks.",
        "",
        "| Group | Metric | Value |",
        "|---|---|---|",
    ]
    lines += [f"| {g} | {m} | {v} |" for g, m, v in rows]
    lines += [
        "",
        "End-to-end latency per workflow:",
        "",
        "| Workflow | n | p50 ms | p95 ms | p99 ms |",
        "|---|---|---|---|---|",
    ]
    for wf, d in lat["e2e_by_workflow"].items():
        lines.append(f"| {wf} | {d['n']} | {_fmt(d['p50_ms'])} | {_fmt(d['p95_ms'])} | {_fmt(d['p99_ms'])} |")
    return "\n".join(lines) + "\n"
