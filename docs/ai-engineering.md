# AI engineering in HAFIZAL-GHIDHA v2

How the system is engineered end to end: the harness that runs agents, the loops that
improve it, and the disciplines (context, tools, memory, orchestration, guardrails, evals,
human review, tracing) that keep it safe and measurable. Every claim here points to code and
to a test that proves it (`tests/scenarios/test_ai_engineering.py` unless noted).

```mermaid
flowchart LR
  U[User / officer] --> API[FastAPI<br/>auth · rate limit · correlation ID]
  API --> G1[Ask graph<br/>routing + reflection]
  API --> G2[Case graph<br/>supervisor + parallel + HITL]
  G2 --> H[Agent harness<br/>bounded tool loop]
  H --> T[Tool registry<br/>allowlist · schemas · caps]
  G1 & G2 --> CB[Context builder]
  CB --> GW[APIM AI gateway] --> M[(Azure OpenAI<br/>fast · strong · alternate)]
  G1 & G2 & H --> GR[Guardrail pipeline]
  G1 & G2 --> MEM[(Memory<br/>session · long-term)]
  G2 --> HR{{H1-H4 human review}}
  G1 --> RQ{{Review queue}}
  RQ --> LOOP[Golden candidates → evals → fix tasks]
  G1 & G2 & H & T --> TR[(Traces · App Insights)]
```

## 1. Agent harness: `ghidha_agents/harness.py`

The harness is the runtime around a model that makes it an agent: it owns the loop, not the
model. It is used **inside** one graph node when a step needs the model to choose tools (the
regulation research agent); edges between nodes stay in code.

| Concern | Implementation | Test |
|---|---|---|
| Loop | act → observe → act, `max_steps` (5) | `test_harness_budget_and_model_outage` |
| Protocol | JSON-schema structured output (`ACTION_SCHEMA`), provider-neutral | `test_harness_default_agent_...` |
| Repair | one repair turn for invalid JSON or invalid final | `test_harness_repairs_invalid_json_once` |
| Grounded final | final may only cite keys tools returned | `test_harness_rejects_ungrounded_final_citations` |
| Loop detection | identical call short-circuited; 3rd repeat stops | `test_harness_detects_tool_loops` |
| Context growth | older observations compacted past `max_context_chars` | `test_harness_compacts_old_observations` |
| Budgets | steps, tokens, seconds; added to the case budget | trajectory T4 |
| Failure | model outage → `model_unavailable` → node falls back to code search | `test_case_graph_uses_the_research_agent_and_falls_back_to_code` |

Stop reasons are explicit (`final`, `max_steps`, `budget_*`, `loop_detected`,
`invalid_output`, `ungrounded_final`, `model_unavailable`) and recorded in the trace.

## 2. Loop engineering

Three loops, all encoded in the repository so a lesson isn't "learned" until it is a test,
an eval case or a rule.

```mermaid
flowchart LR
  subgraph Build loop
    PR[pull request] --> CI[CI: lint, types, tests] --> E[eval gate<br/>compare vs baseline] --> R[human review]
  end
  subgraph Product loop
    T[traces + feedback] --> Q[review queue] --> RV[human review] --> GC[golden candidate] --> E
    RV --> LM[lesson memory]
  end
  subgraph Agent loop
    A[act] --> O[observe] --> A
  end
```

| Loop | Where |
|---|---|
| Agent loop | the harness (above) |
| Build loop | `.github/workflows/ci.yml` (ruff, strict mypy, pytest with coverage, corpus check) and `eval.yml` (offline evals against baselines) on every pull request |
| Regression gate | `evals/loop/compare.py` against `evals/baselines/*.json`: fail on a >2-point drop, Arabic >5 points below English (once slices have ≥30 questions), any red-team failure, and any **per-item** regression (a question that loses its first-ranked hit, a source that drops out, a newly ungrounded answer), because an average can stay flat while single questions get worse ([ADR 0013](adr/0013-paired-per-item-regression-gates.md)); `agent_metrics.regression` holds the paired checks |
| Product loop | `POST /review/answers/{id}` → golden candidate (`GET /review/golden-candidates`) + approved lesson → added to the golden set → the failing case becomes a regression test |
| Judge calibration | `evals/loop/judge_calibration.py`: Cohen's kappa judge vs human consensus; the judge may gate only at κ ≥ 0.6 per language |

## 3. Context engineering: `ghidha_agents/context_builder.py`

Every model prompt is assembled from typed sections, not string concatenation.

| Rule | Why |
|---|---|
| System + rule pack first, byte-stable | Azure prompt caching reuses the prefix (cached tokens are cheaper; tracked per call) |
| Untrusted text in `<data>` blocks, never in the system role | prompt-injection resistance |
| One section per passage, priority = rank | over budget, the lowest-ranked passage goes first, never mid-passage |
| Required sections (system, question, findings, outcome) never drop | correctness |
| Memory and precedents are low-priority, labelled "context only, never a source" | they inform; they don't ground or decide |
| `context_report` on every answer | tokens per section, trimmed, dropped, cacheable prefix → in the trace |

Upstream of the builder, the RAG pipeline already did rewrite → expand → hybrid search →
filters → rerank → dedup → MMR → parent expansion → compression.

## 4. Tool design: `ghidha_agents/tools.py`

| Principle | Implementation |
|---|---|
| One job per tool, verb_noun name | `search_regulations`, `get_source`, `assess_shipment`, `simulate_shipment`, `required_evidence`, `list_products` |
| Description says *when* to use it | `when_to_use` in every model-facing spec |
| Typed arguments | Pydantic → JSON Schema (`Tool.spec()`) |
| Bounded results | `render_result` caps size with an explicit "call get_source for full text" marker |
| Actionable errors | bad args return the expected schema; unknown keys say to search first |
| Least privilege | per-agent allowlist; all tools read-only |
| Scope from the request, not the model | `tenant_id` is injected; a model-supplied tenant is denied |
| Same tools for internal agents and external AI clients | MCP server (`ghidha_api/mcp_server.py`) uses the registry |

## 5. Memory architecture: `memory.py`, `long_term_memory.py`

| Layer | What | Store (prod) | Lifetime | Written by |
|---|---|---|---|---|
| Working | graph state | LangGraph checkpointer (PostgreSQL) | request / case | graph |
| Short-term | last 5 turns: redacted question, jurisdictions, outcome, cited keys (no answer text) | Managed Redis | 1 h | Ask graph |
| Episodic | precedents from human overrides/changes | PostgreSQL | 365 d | case finalize, only after H4 sign-off |
| Lessons | reviewer notes on wrong answers | PostgreSQL → golden set | 365 d | answer review |
| Semantic | law, standards, rules | AI Search + rule pack | corpus version | ingestion (admin-approved) |
| Procedural | how to behave | versioned prompts | release | PR |

Write policy (guardrail `check_memory_write`): a named human approver, a tenant, no PII.
Recall is tenant-scoped, expiry-aware, and advisory: a precedent reaches the drafting model
labelled as context and can never change the rules-engine outcome
(`test_override_becomes_a_precedent_that_informs_the_next_draft`). `DELETE /memory/{id}`
(senior QA) supports correction and erasure.

## 6. Orchestration patterns

| Pattern | Where | Why here |
|---|---|---|
| Routing | Ask: risk router fast/strong; intent → refuse | cheap model for routine, strong for Arabic/risk |
| Reflection | Ask: verify → escalate once; Case: draft ⇄ verify ≤ 2 | quality without unbounded loops |
| Supervisor (code) | Case graph edges | auditable; no LLM decides the flow |
| Parallel fan-out/fan-in | `Send` per evidence file; regulation ‖ evidence gaps | latency |
| Agent-in-node | research agent via harness inside `regulation` | the one place where tool choice helps |
| Human-in-the-loop | H1-H4 `interrupt()`, resume on any replica | decisions belong to people |
| Fallback chain | tier → alternate → degraded; search → local index | availability |

Deliberately **not** used: LLM supervisor, free agent-to-agent chat, model-decided outcomes.

## 7. Guardrails: `ghidha_agents/guardrails.py`

One pipeline, four stages, every decision recorded on the answer (`guardrails`) and traced.

| Stage | Guards |
|---|---|
| Input | length · PII redaction · Prompt Shields |
| Tool | allowlist · denied tools · per-run and per-tool caps · tenant injection |
| Output | citations only from supplied keys · no disposition language · Content Safety |
| Memory | human approver · tenant · no PII |
| Structural | outcome only from the rules engine (write-once); approver identity from the token |

## 8. Evals

| Layer | Runner | Gate |
|---|---|---|
| Unit / contract / scenario | `pytest` (229 tests) | all pass, 85% coverage |
| Retrieval | `evals.runners.retrieval_eval [--ablation]` | baseline compare |
| Answers + red team | `evals.runners.answer_eval` | baseline compare; 0 release recommendations |
| Trajectory | `evals.loop.trajectory` (35 runs: 5 products × 7 faults) | T1-T7 all pass |
| Judge calibration | `evals.loop.judge_calibration` | κ ≥ 0.6 to gate |
| Live (staging) | same runners with `GHIDHA_USE_FAKES=false` | plan targets |

## 9. Human review

| Point | Who | Effect |
|---|---|---|
| H1 confirm evidence | officer | low-confidence or conflicting fields corrected |
| H2 missing evidence | officer | new files re-assessed, or stays insufficient data |
| H3 approve / return / override | officer | return → redraft; override → H4 |
| H4 second sign-off | senior QA, different person | final; overrides become precedents |
| Answer review | officer | verdict, corrected answer, citations → golden candidate + lesson |

Reviewers see the full decision trace: `GET /traces/{request_id}`.

## 10. Tracing: `ghidha_agents/tracing.py`

One trace per request; spans for every graph node, every model attempt (GenAI semantic
conventions: model, tier, purpose, tokens, cached tokens, TTFT, fallback step, error),
every tool call, every harness step, and guardrail stages. Correlation ID, request ID,
tenant and case ID ride on every span. No prompt or answer text on spans.
Exported to Application Insights in Azure; in-memory exporter in tests
(`test_trace_tree_covers_nodes_model_calls_tools_and_guardrails`).
