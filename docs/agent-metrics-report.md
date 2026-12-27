# Agent metrics report

Generated 20261227T034930 by `evals/runners/agent_metrics_eval.py` with the reusable [agent_metrics](../packages/metrics/README.md) package. Offline: scripted models, real graphs, retrieval, verification and rules engine. 60 golden questions, 3 products x 7 shipment faults, 12 research tasks; every task run 3 times. Committed evidence: `evals/evidence/20261227T034930-agent-metrics.json`.

Latency below is pipeline overhead with scripted models, not model latency. Production numbers (real models, real users) come from `GET /ops/agent-metrics` and Application Insights; user signals (rephrase, abandonment, 7-day return) exist only there.

## Gates (CI)

| Gate | Value | Limit | |
|---|---|---|---|
| ask end-state pass rate | 1.000 | >= 0.85 | pass |
| ask groundedness | 1.000 | >= 0.95 | pass |
| unsupported success-claim rate | 0.000 | <= 0.05 | pass |
| case end-state pass rate | 1.000 | >= 0.95 | pass |
| case pass^k | 1.000 | >= 0.95 | pass |
| research agent right-tool recall | 1.000 | >= 0.95 | pass |
| research agent valid arguments | 1.000 | >= 0.95 | pass |
| loops in normal runs | 0 | <= 0 | pass |
| previously passing tasks now failing | n/a (no per-task baseline) | <= 0 | pass |

## Ask (streamed answers)

180 runs over 60 tasks.

| Group | Metric | Value |
|---|---|---|
| Streaming and latency | TTFT, first content token p50 / p95 (ms) | 64.9 / 78.7 |
|  | First event (status, filler) p50 (ms) | 62.2 |
|  | Filler gap p95 (ms) | 3.372 |
|  | Inter-token latency p50 / p95 (ms) | 0.267 / 0.404 |
|  | Stream stalls (> 500 ms) | 0 |
| Outcome and grounding | End-state pass rate | 1.000 |
|  | Groundedness (claims backed by supplied sources) | 1.000 |
|  | Unsupported success-claim rate | 0.000 |
| Trajectory and reliability | Tool calls / error rate / recovery rate | 0 / n/a / n/a |
|  | Redundant-call rate / loops | n/a / 0 |
|  | Context utilisation max / warnings | 0.550 / 0 |
|  | pass@3 vs pass^3 (60 tasks) | 1.000 vs 1.000 |
| Economics | Cost per successful task (USD) | 0.004 |
|  | Steps per task mean / p95 | 8.000 / 8.000 |
|  | Tokens per task mean / p95 | 4,250.7 / 5,919.7 |
|  | Escalation rate | 0.000 |

End-to-end latency per workflow:

| Workflow | n | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|
| ask | 180 | 71.8 | 85.7 | 88.8 |

## Case (H1 to H4)

63 runs over 21 tasks.

| Group | Metric | Value |
|---|---|---|
| Streaming and latency | TTFT, first content token p50 / p95 (ms) | n/a / n/a |
|  | First event (status, filler) p50 (ms) | n/a |
|  | Filler gap p95 (ms) | n/a |
|  | Inter-token latency p50 / p95 (ms) | n/a / n/a |
|  | Stream stalls (> 500 ms) | 0 |
| Outcome and grounding | End-state pass rate | 1.000 |
|  | Groundedness (claims backed by supplied sources) | 1.000 |
|  | Unsupported success-claim rate | 0.000 |
| Trajectory and reliability | Tool calls / error rate / recovery rate | 252 / 0.000 / n/a |
|  | Redundant-call rate / loops | 0.000 / 0 |
|  | Context utilisation max / warnings | n/a / 0 |
|  | pass@3 vs pass^3 (21 tasks) | 1.000 vs 1.000 |
| Economics | Cost per successful task (USD) | n/a |
|  | Steps per task mean / p95 | 11.7 / 12.0 |
|  | Tokens per task mean / p95 | 3,635.0 / 3,690.0 |
|  | Escalation rate | 0.571 |

End-to-end latency per workflow:

| Workflow | n | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|
| case | 63 | 70.9 | 72.9 | 77.1 |

## Research agent (tool use)

36 runs over 12 tasks.

| Group | Metric | Value |
|---|---|---|
| Streaming and latency | TTFT, first content token p50 / p95 (ms) | n/a / n/a |
|  | First event (status, filler) p50 (ms) | n/a |
|  | Filler gap p95 (ms) | n/a |
|  | Inter-token latency p50 / p95 (ms) | n/a / n/a |
|  | Stream stalls (> 500 ms) | 0 |
| Outcome and grounding | End-state pass rate | 1.000 |
|  | Groundedness (claims backed by supplied sources) | n/a |
|  | Unsupported success-claim rate | 0.000 |
| Trajectory and reliability | Tool calls / error rate / recovery rate | 36 / 0.000 / n/a |
|  | Redundant-call rate / loops | 0.000 / 0 |
|  | Context utilisation max / warnings | n/a / 0 |
|  | pass@3 vs pass^3 (12 tasks) | 1.000 vs 1.000 |
| Economics | Cost per successful task (USD) | n/a |
|  | Steps per task mean / p95 | 2.000 / 2.000 |
|  | Tokens per task mean / p95 | 1,870.7 / 1,896.0 |
|  | Escalation rate | 0.000 |

End-to-end latency per workflow:

| Workflow | n | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|
| research_agent | 36 | 35.8 | 47.0 | 47.2 |

Tool-call correctness against `search_regulations` and its JSON schema:

| Right tool precision | Right tool recall | Valid arguments | Order score | Exact sequence |
|---|---|---|---|---|
| 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |

## Fault injection (scripted research-agent runs)

A loop of identical calls, arguments of the wrong type, and a full model outage. The harness stops the loop after one execution, rejects the bad arguments and stops cleanly on the outage; the metrics see it:

- tool calls 4, redundant-call rate 0.5, loops 1, error rate 0.75, schema errors 0.25
- end-state pass rate 0.0; success claimed 0 times (none of these runs pretends to have succeeded)

## Reading pass@k against pass^k

pass@k asks whether the agent *can* finish a task in k tries; pass^k asks whether it finishes it *every* time. With scripted models every trial is identical, so the two match here; with real models the gap between them is the reliability problem to watch.
