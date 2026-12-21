# Production concepts → HAFIZAL-GHIDHA v2

How each concept in *AI Agent Architecture Diagrams* (19 slides) is applied to this project,
which Azure service replaces the AWS one on the slide, where the code is, and which test
proves it. Everything below runs and is tested **offline**; Azure calls are exercised
against mocked HTTP.

## AWS on the slides → Azure in this project

| Slide (AWS / generic) | Azure here | Where |
|---|---|---|
| API Gateway / ALB | Front Door + WAF (Phase 4), API Management AI gateway for models | `infra/modules/apim.bicep`, `infra/policies/openai-gateway.xml` |
| EKS / Kubernetes | Azure Container Apps (multi-revision, probes, autoscale) | `infra/modules/containerapps.bicep` |
| LangServe | FastAPI SSE endpoints directly (LangServe is in maintenance mode) | `apps/api/ghidha_api/main.py` |
| Bedrock (Claude/Nova/Titan) | Azure OpenAI fast + strong + embedding deployments; alternate Foundry model | `infra/modules/ai.bicep`, `ghidha_adapters/azure_openai.py` |
| AgentCore Runtime / Memory | LangGraph + checkpointer (PostgreSQL), session memory (Managed Redis) | `case_graph.py`, `memory.py`, `redis.bicep` |
| OpenSearch / Pinecone | Azure AI Search (BM25 `ar.microsoft` + vectors + semantic ranker) | `azure_search.py`, `index_schema.py` |
| DynamoDB / Aurora | Azure Database for PostgreSQL | `infra/modules/postgres.bicep` |
| S3 | Blob Storage (immutable audit container) | `infra/modules/storage.bicep` |
| ElastiCache / Redis | Azure Managed Redis | `infra/modules/redis.bicep`, `redis_cache.py` |
| Cognito / IAM / Cedar | Entra ID app roles + managed identities + RBAC | `auth.py`, `roles.bicep` |
| Bedrock Guardrails | Azure AI Content Safety (Prompt Shields, text analysis) + code guards | `content_safety.py`, `guards.py` |
| CloudWatch / X-Ray / LangSmith | Application Insights + Log Analytics + OpenTelemetry; LangSmith optional in dev | `monitoring.bicep`, spans in graphs |
| Secrets Manager / KMS | Key Vault + managed identities (no keys anywhere) | `keyvault.bicep` |

## Slide by slide

| Slide | Concept | Applied as | Tests |
|---|---|---|---|
| Hallucination | RAG, context, fact-check, low temperature, human review | Retrieval-only answers; citation keys checked in code; strong-model judge per claim; temperature only where the deployment supports it; `needs_review` queue; H3/H4 | `test_fabricated_citation_never_shown_as_verified`, `test_judge_unavailable_means_needs_review_not_verified` |
| MCP | Standard tool protocol | MCP server exposing 6 read-only tools through the same registry and allowlist | `test_mcp_server_lists_and_calls_tools` |
| 1. Big picture | Layered stack | User → FastAPI → LangGraph (Ask, Case) → APIM → Azure OpenAI; AI Search, Postgres, Blob, Redis; App Insights | `test_sse_contract_and_answer_record` |
| 2. Request lifecycle | AuthN, rate limit, validation, streaming, post-processing | Entra roles; per-user token bucket (only accepted requests count); Pydantic; SSE; output guard + content safety; memory; traces | `test_role_checks`, `test_rate_limit_returns_429...` |
| 9. Observability | Traces, metrics, logs, alerts, correlation IDs | OTel span per node; `ask_completed` record; `/metrics`; `X-Correlation-ID` on every response and error; 4 Azure Monitor alerts | `test_correlation_id_is_echoed_or_generated`, `test_metrics_after_traffic` |
| 10. Identity & security | Least privilege, zero trust, guardrails, tool permissions, data access | Managed identities, RBAC per service, local auth off; tenant 404 isolation; tool allowlists; permission-aware retrieval; approver identity from the token only | `test_case_over_http_with_idempotency_roles_and_tenant_isolation`, `test_permission_aware_retrieval...` |
| 12. Chunking | Legal docs → paragraph/parent document | Section chunks (~700 tokens) with parent pointers; parent-document expansion merges small sections and cites the section key | `test_parent_expansion_cites_the_section_and_lists_children` |
| 15. Streaming | TTFT, prompt caching, timeout + fallback for slow models | Token streaming end to end; stable prompt prefix; first-token timeout (6 s) then next tier; `reset` event | `test_slow_first_token_falls_through_to_next_tier`, `test_mid_stream_failure_resets_client_and_falls_back` |
| 16. Multi-agent patterns | Supervisor, parallel, sequential, reflection | Case graph: code supervisor; parallel file parsers (`Send`) and regulation ‖ evidence-gap agents; draft → verify → redraft (≤2) | `test_intake_parses_files_in_parallel_before_merge`, `test_reflection_loop_redrafts_then_flags_for_signoff` |
| 17. FastAPI architecture | Error handling, idempotency, health, metrics | Error envelope 401/403/404/409/422/429/500 with correlation ID; `Idempotency-Key` on case creation; `/health`, `/ready`, `/metrics` | `test_error_envelope_carries_correlation_id` |
| 29. Agent design patterns | Routing, reflection, HITL, hierarchical | Ask = routing + reflection; Case = supervisor + parallel + reflection + 4 human checkpoints | case + ask suites |
| 31. Failure modes | Hallucination, wrong tool, loops, context overflow, bad retrieval, auth, timeouts, races | Verifier; tool allowlist + schema validation; `recursion_limit` + budgets + max rounds; context-overflow guard; rerank + filters; least privilege; timeouts + breakers; write-once outcome + idempotency | `test_unknown_tool_and_bad_arguments_are_rejected`, `test_budget_caps_model_calls_in_worst_case`, `test_outcome_is_write_once_for_the_same_evidence` |
| 33. Production checklist | Model pinning, fallback, prompts versioned, memory, RAG, HITL, IaC, evals, CI/CD | Pinned deployments, `NoAutoUpgrade`; fallback chain; versioned prompts; golden + red-team sets; Bicep + azd + GitHub Actions; canary revisions | `tests/adapters/test_infra.py`, `evals/` |
| RAG optimisation layer | Rewrite, expand, hybrid, filter, rerank, compress, diversify, top-k | Model rewrite (AR/EN), glossary expansion, BM25 + vectors (RRF), pre-ranking filters (jurisdiction, tenant, topics, date in force), rerank, dedup, MMR, parent expansion, extractive compression, token budget | `tests/scenarios/test_rag_scenarios.py`, ablation below |
| Token & cost (top 20) | Caching, routing, max_tokens, budgets, monitoring | Exact cache (Redis); semantic cache off by default; risk router fast/strong; `max_output_tokens` per node; budgets in state; cost per call; APIM per-user TPM + per-tenant monthly quota | `test_exact_cache_hit_makes_zero_model_calls`, `test_cost_and_token_accounting_per_call` |
| RAG bottlenecks (top 20) | Data quality, stale knowledge, missing citations, error handling, HITL | Corpus versions + hash check; citation keys; fallback retriever (local index in the image); no-sources outcome instead of guessing | `test_fallback_retriever_uses_local_index_when_primary_fails`, `test_ask_with_retrieval_down_never_crashes...` |
| Enterprise agent | Planner, memory, tool router, LLM | Code planner (graph edges), session memory, tool registry, tiered LLMs | None |
| 15 techniques | Semantic cache, prompt cache, permission-aware retrieval, dedup, evals | All implemented; semantic cache behind a flag | see above |
| Final architecture | Cache → retrieval → rerank → prune → LLM → output with citations | Ask graph order exactly | `test_sse_contract_and_answer_record` |

## Fallback chain (models and data)

| Failure | What happens | Test |
|---|---|---|
| 429/5xx on a deployment | APIM retries once, then the backend pool fails over (second region if configured) | policy test |
| Preferred tier fails, stalls or times out | Other tier (step 3) | `test_slow_first_token...`, `test_transient_failure...` |
| Both Azure OpenAI tiers fail | Alternate Foundry model (step 4, Ask only, flag) | `test_alternate_provider_then_degraded` |
| Everything fails | Degraded: rules outcome (cases) or cited sources (Ask), never an error | same |
| A tier keeps failing | Circuit breaker skips it for 30 s; half-open probe | `test_circuit_breaker_*` |
| Model dies mid-stream | `reset` event, next tier streams | `test_mid_stream_failure...` |
| AI Search down or slow (3 s) | Local index in the container serves | `test_search_outage_falls_back_to_local_index` |
| All retrieval down | `no_sources`, no generation | `test_ask_with_retrieval_down...` |
| Judge down | Answer is `needs_review`, never shown as verified | `test_judge_unavailable...` |
| Drafting model down | Code-built memo from findings; still goes to H3 | `test_all_models_down_still_produces_a_code_memo` |
| Redis down | Cache miss, request continues | `test_redis_cache_adapter_roundtrip_and_outage` |
| Content Safety down | Fails open by default (outcome never comes from a model); `fail_closed=True` available | `test_prompt_shield_detects_attacks_and_fails_open_or_closed` |

## Retrieval ablation (local, 48-question seed set)

| config | recall@3 | recall@10 | MRR | nDCG@10 | MRR ar | MRR en |
|---|---|---|---|---|---|---|
| bm25 | 0.938 | 1.000 | 0.806 | 0.853 | 0.767 | 0.768 |
| vector (hashed n-grams) | 0.885 | 0.917 | 0.771 | 0.806 | 0.708 | 0.716 |
| hybrid | 0.906 | 1.000 | 0.859 | 0.894 | 0.833 | 0.801 |
| hybrid + rerank | 0.917 | 1.000 | 0.862 | 0.897 | 0.833 | 0.812 |
| full pipeline (what the LLM sees) | 0.906 | 1.000 | 0.831 | 0.874 | 0.814 | 0.775 |

The local vector arm is a hashed character n-gram embedder, not a semantic model, and the
reranker is lexical, not a cross-encoder. In Azure these become the embedding deployment
and the semantic ranker; rerun `--backend azure --ablation` there before choosing (ADR).
The pipeline trades a little MRR for diversity (MMR) and section-level context.

## What is not proven offline

- Real model quality (faithfulness, Arabic fluency): needs the live answer eval on staging.
- Real Azure latency (TTFT p95 ≤ 1.5 s) and the load test.
- Managed Redis with Entra ID auth: the adapter is tested with fakeredis; production needs
  the `redis-entraid` credential provider wired in `factory.build_cache`.
- PostgreSQL checkpointer: tests use `InMemorySaver` with the same interface; add
  `langgraph-checkpoint-postgres` when `deployCaseStore` is turned on.
