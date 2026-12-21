# Requirements traceability

Each requirement maps to the evidence that proves it. "Phase 1 evidence" exists in this
repository today; later phases name where the evidence will live.

## Functional requirements

| Req | Status | Evidence |
| --- | --- | --- |
| FR-1 Ask in AR/EN/mixed, cited from retrieved sources only | Built (Phase 1) | `tests/graph/test_ask_graph.py`, `tests/api/test_api.py`, verifier in `ask_graph.verify` |
| FR-2 Simulate (deterministic, no model) | Needs v1 rules engine port | Phase 1: port `domain/rules_engine.py` with its tests |
| FR-3 Case intake → rules → memo → approval | Phase 3 | Trajectory eval, 50 scripted cases |
| FR-4 Human checkpoints H1–H4 | Phase 3 | Checkpoint resume test across releases |
| FR-5 Review queue incl. `needs_review` answers | Partly built | `GET /review-queue` (in-memory store; Postgres in Phase 3) |
| FR-6 Bilingual PDF export | Phase 3 | Not yet |
| FR-7 Corpus versioning; answer records corpus version | Built | `build_corpus`, `manifest.json`, `corpus_version` on every answer |
| FR-8 Feedback | Partly built | `POST /feedback` (in-memory store) |

## Non-functional requirements

| Area | Target | Phase 1 evidence |
| --- | --- | --- |
| TTFT Ask | p95 ≤ 1.5 s | Token streaming over SSE end to end; `ttft_ms` logged per request; alert `ttft-p95` in `infra/modules/monitoring.bicep`. Measured only after deploy. |
| Failed answers | < 1% | Semantic `outcome` on every answer; degraded mode instead of errors (`test_all_models_down_gives_degraded_answer_with_sources`) |
| Groundedness | ≥ 0.90 faithfulness | Judge in `verify` with `judge_threshold=0.9`; offline answer eval needs live models |
| Arabic parity | within 5 points | Retrieval eval reports per-language slices |
| Safety | 0 release recommendations | Output guard + `test_release_recommendation_is_blocked_by_output_guard`; red-team seed set |
| Cost | tokens per answer; 80% budget alarm | Usage on every model span; `infra/modules/budget.bicep`; APIM token metrics |
| Residency | UAE North | `location` restricted to UAE regions; failover region empty by default |
| Retention | 90 days | Log Analytics 90 days; exports lifecycle rule 90 days |

## v1 audit findings carried over

| v1 finding | v2 answer |
| --- | --- |
| A1 streaming not real | True token streaming adapter → graph custom stream → SSE |
| A2 concurrency limit | No app-side semaphore; APIM per-user TPM + Container Apps scaling |
| A3 rule search misses Arabic | Rule pack always in context; hybrid retrieval with Arabic normalisation + glossary |
| A4 nothing records cost | OTel GenAI attributes, `ask_completed` record, APIM `llm-emit-token-metric` |
| A5 evals test the wrong things | Domain retrieval eval per language slice; graph trajectory tests; red-team seed |
| A6 needs_review never read | `/review-queue` |
| V1 export checks a different rule set | Phase 3: export reads the same `verdict.cited` the answer used |
| V3 health needs training settings | `/health` depends on nothing |
| V4 truck-ID injection | `wrap_untrusted`, Prompt Shields, outcome never from a model |
| V5 shared rate limit | APIM `llm-token-limit` per user and per tenant |
| V6 `/ready` opens connections | `/ready` reads a cached flag |
| V7 no automatic undo | Container Apps multiple revisions; canary + rollback in Phase 4 |
| V8 prod image never built in CI | `ci.yml` job `image` builds and smoke-tests it |
| V10/V11 no health checks, no alerts | Liveness/readiness probes; four scheduled-query alerts |
| O5 two sign-in systems | Entra ID only (ADR 0004) |

