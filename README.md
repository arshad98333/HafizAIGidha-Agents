# HAFIZAL-GHIDHA v2

Arabic-first cold-chain compliance assistant for the six GCC states, built on Azure AI
services. Phase 0 (foundations) and Phase 1 (the Ask graph) of the v2 build.

> **Advisory only.** No model makes a release or reject decision. Thresholds and the legal
> corpus await domain-expert sign-off.

## What works today (offline, 274 tests)

AI engineering guide (harness, loops, context, tools, memory, orchestration, guardrails,
evals, human review, tracing): [docs/ai-engineering.md](docs/ai-engineering.md).

How every concept from the production-architecture slides maps to Azure, code and tests:
[docs/production-concepts.md](docs/production-concepts.md). Latest run:
[docs/test-report.md](docs/test-report.md).

1,000-question golden evaluation (methods, CIs, ablations, slices, safety, limitations):
[docs/evaluation-report.md](docs/evaluation-report.md). Measured results: [ACHIEVEMENTS.md](ACHIEVEMENTS.md). How it was built, phase by phase — what
worked, what broke and the decisions taken: [docs/agentic-lifecycle.md](docs/agentic-lifecycle.md).

- **Ask agent** (routing + reflection): input guard (PII, Prompt Shields) → understand
  (+ session memory) → exact cache → RAG pipeline → risk router → streamed generation →
  citation check + strong-model judge → one escalation → content safety → answer.
- **Case agents** (supervisor + parallel + reflection + human-in-the-loop): parallel
  evidence parsers → rules engine (write-once outcome) → regulation ‖ evidence-gap agents →
  bilingual memo ⇄ verifier (≤2 rounds) → H1–H4 checkpoints → signed record with audit hash.
- **RAG**: hybrid BM25 + vector with RRF, filters before ranking (jurisdiction, tenant,
  topic, date in force), rerank, dedup, MMR, parent-document expansion, compression,
  token budget; Azure AI Search with the shipped local index as fallback.
- **Fallback models**: preferred tier → other tier → alternate Foundry model → degraded;
  first-token and total timeouts, circuit breakers, mid-stream reset; APIM retries and
  region failover underneath.
- **Tools + MCP**: typed read-only tools with per-agent allowlists, served to external AI
  clients by an MCP server.
- **Platform**: Entra roles, tenant isolation, rate limits, idempotency, correlation IDs,
  error envelope, `/metrics`, cost per answer, OTel traces, Bicep for every Azure service.

## Run it locally (no Azure needed)

One command, same on Windows PowerShell, macOS and Linux:

```bash
uv sync
uv run python scripts/ghidha.py            # clean caches, then lint, format, types, tests, corpus check
uv run python scripts/ghidha.py eval       # offline evals + regression gates against evals/baselines
uv run python scripts/ghidha.py golden     # 1,000-question golden eval (~6 min) + docs/evaluation-report.md
uv run python scripts/ghidha.py up         # local stack (Docker Compose)
uv run python scripts/make_release.py      # clean release zip → dist/ (no caches, tooling or secrets)
```

Individual tools:

```bash
uv run python -m evals.runners.test_report        # all tests → docs/test-report.md
uv run python -m evals.runners.retrieval_eval --ablation
uv run python -m evals.runners.answer_eval        # full agent over the golden + red-team sets
uv run python -m evals.runners.golden_eval        # 1,000-question golden eval (~6 min) → evals/results/
uv run python -m evals.runners.golden_report      # → docs/evaluation-report.md
GHIDHA_AUTH_DISABLED=true uv run uvicorn ghidha_api.main:app --reload
curl -N -X POST localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question":"ما هي غرامة بيع غذاء فاسد في الإمارات؟"}'
```

Locally the models are deterministic fakes, so answers are placeholders that cite the
right sources; retrieval, routing, verification, fallback and streaming are real.

## Deploy to Azure (keyless)

No keys anywhere: every service uses Entra ID tokens from managed identities, enforced by deny
policies on the resource group ([ADR 0009](docs/adr/0009-keyless-azure.md)). Requires the Azure
Developer CLI ≥ 1.20 and `az login` with Owner (or Contributor + User Access Administrator +
Resource Policy Contributor) on the subscription.

```bash
az login && azd auth login
azd env new ghidha-dev
azd env set AZURE_LOCATION uaenorth
azd env set GHIDHA_OWNER_EMAIL you@example.com
azd up                                                  # provision + deploy
GHIDHA_USE_FAKES=false uv run python -m ghidha_adapters.ingest           # index the corpus
GHIDHA_USE_FAKES=false uv run python -m evals.runners.retrieval_eval --backend azure --gate plan
GHIDHA_USE_FAKES=false uv run python -m ghidha_adapters.ingest --move-alias  # after the eval passes
```

Model versions are pinned from the Foundry catalog. GPT-5.4 models run on `GlobalStandard`
(prompts may be processed outside the UAE; see ADR 0003). For keyless CI, run
`infra/scripts/setup-github-oidc.sh <org>/<repo> dev rg-ghidha-dev` once.

## Layout

```
apps/api/                 FastAPI, auth, SSE
packages/domain/          router, budgets, rule pack (no I/O)
packages/agents/          Ask graph, guards, fallback chain, versioned prompts
packages/rag/             normalisation, glossary, chunking, index schema, retrieval
packages/ports/           interfaces, models, fakes
packages/adapters/        Azure OpenAI via APIM, AI Search, Content Safety, settings
data/sources/             v1 GCC law profiles (+ guardrails/ for the v1 rule pack)
corpus/                   versioned corpus builds
evals/                    datasets and runners
infra/                    Bicep, APIM policy, azd parameters
docs/                     ADRs, runbooks, evaluation and test reports, traceability
```

## Not done yet

- v1 rule pack (85 rules): not in this repo yet. Put the JSON rule files in
  `data/sources/guardrails/` (the path `GHIDHA_RULE_PACK_DIR` reads) and add that folder back to
  the Dockerfile. Until then every answer carries the `rule_pack_missing` notice.
- Web UI (Arabic RTL + English): not started; the API's SSE contract is the interface.
- Live evals: answer quality, judge calibration (kappa), load test — need the subscription.
- The 1,000-question golden set and the 48-question retrieval seed are not yet labelled by
  native Arabic-speaking QA staff.
- Phase 2+: Arabic primary legal texts with Document Intelligence OCR, ingestion job on
  Container Apps, Redis cache, web UI, private networking and
  Front Door.
