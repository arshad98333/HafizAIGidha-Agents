# agent-metrics

Evaluation metrics for LLM agents, independent of any framework or vendor. Standard library
only: feed it timestamps, tool calls, outcomes and costs from LangGraph, OpenAI Agents, Semantic
Kernel, your own loop or production logs.

```bash
pip install ./packages/metrics      # or add the folder to your monorepo
```

| Group | Metric | Function |
|---|---|---|
| Streaming and latency | TTFT on the first *content* token, with the filler gap exposed | `latency.ttft` |
| | Inter-token latency: p50, p95, max, jitter, stalls | `latency.itl` |
| | End-to-end p50 / p95 / p99 **per workflow** | `latency.e2e_by_workflow` |
| Outcome and grounding | End-state pass (environment state matches the goal) | `outcome.end_state_pass` |
| | Groundedness: claims backed by supplied sources | `outcome.groundedness` |
| | Unsupported success-claim rate ("done" when verification says no) | `outcome.unsupported_success_rate` |
| Trajectory and reliability | Tool-call correctness: right tool, valid arguments, order | `trajectory.tool_call_correctness` |
| | Loop, redundant-call, retry, error, timeout and recovery rates | `trajectory.reliability` |
| | Context-window utilisation with warn and critical levels | `trajectory.context_utilization` |
| | `pass@k` (can it succeed) vs `pass^k` (does it succeed every time) | `trajectory.pass_at_k`, `trajectory.pass_hat_k` |
| Economics and user signals | Cost per successful task, failures and judge overhead included | `economics.cost_per_success` |
| | Steps and tokens per task, drift against a baseline | `economics.distribution`, `economics.drift` |
| | Rephrase, abandonment, escalation and N-day return rates | `economics.rephrase_rate` and friends |

`report.summarize(runs)` turns a list of `Run` records into one dictionary with every metric,
and `report.to_markdown(summary)` renders it.

```python
from agent_metrics import Run, StreamEvent, report

runs = [
    Run(
        task_id="q1",
        workflow="ask",
        e2e_ms=820,
        success=True,
        claimed_success=True,
        events=[
            StreamEvent(40, "status"),
            StreamEvent(310, "token", "The"),
            StreamEvent(335, "token", " import"),
        ],
        tokens=900,
        cost_usd=0.002,
    )
]
print(report.to_markdown(report.summarize(runs)))
```

Definitions follow common practice: `pass@k` is the unbiased estimator of Chen et al. (2021),
`pass^k` the consistency measure popularised by tau-bench (Yao et al., 2024). Percentiles use
linear interpolation, the same as NumPy's default.
