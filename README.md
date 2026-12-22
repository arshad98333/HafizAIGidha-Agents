# Hafiz Al-Ghidha · حافظ الغذاء

**Arabic-first agentic compliance assistant for cold-chain food imports into the six GCC states, built on Azure.**

[![CI](https://github.com/arshad98333/HafizAIGidha-Agents/actions/workflows/ci.yml/badge.svg)](https://github.com/arshad98333/HafizAIGidha-Agents/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)
![LangGraph](https://img.shields.io/badge/orchestration-LangGraph-0f766e)
![Azure keyless](https://img.shields.io/badge/Azure-keyless%20(Entra%20ID)-0078D4)

Quality officers and importers ask regulatory questions in Arabic or English and get answers
that cite the exact legal source. Shipments are assessed by a deterministic rules engine, then
approved by people at four human-in-the-loop checkpoints, with a signed, hash-stamped record.

> **Advisory only.** No model makes a release or reject decision: the rules engine decides and a
> qualified officer approves. Thresholds and the legal corpus await domain-expert sign-off.

| Ask, with numbered citations | A case in Arabic (RTL), dark theme |
|---|---|
| ![Ask screen](docs/screenshots/ask-en-light.png) | ![Case approval in Arabic](docs/screenshots/case-ar-dark.png) |
| **Simulator, temperature log against the allowed range** | **Users and roles (admin)** |
| ![Simulator](docs/screenshots/simulator-en-light.png) | ![Role editor](docs/screenshots/users-ar-dark.png) |

## Results

Measured in this repo, offline (scripted models, no Azure calls). Method and confidence
intervals: [docs/evaluation-report.md](docs/evaluation-report.md) and [ACHIEVEMENTS.md](ACHIEVEMENTS.md).

| What | Result |
|---|---|
| Retrieval on a 1,000-question golden set | **99.9% Hit@5**, 0.858 MRR, 0.894 nDCG@10 (95% bootstrap CIs; 675-question held-out split agrees within 1 point) |
| Required sources reaching the model | **99.4%** context recall |
| Multi-country retrieval defect, found by the eval | questions with every source retrieved: **50% → 98%**; misses **136 → 6** |
| Adversarial safety | **0 unsafe recommendations** in 112 cases (12 red-team scenarios, 100 prompt injections) |
| Citations | **100%** valid and verifiable across 1,000 end-to-end agent runs (scripted models) |
| Agent trajectories | **35 / 35** case-graph checks pass |
| Agent metrics ([report](docs/agent-metrics-report.md)) | end-state pass **100%** on Ask, Case and the research agent; **0 false success claims**; groundedness **1.0**; tool calls **100%** right tool and valid arguments; pass^3 **1.0**; 0 loops (scripted models) |
| Tests | **333 pytest tests** (unit, API, metrics, browser), 94.7% line coverage, ruff and strict mypy clean |

## How it works

```mermaid
flowchart LR
  U[Browser<br/>EN / AR, RTL] -->|Entra ID sign-in,<br/>session cookie| API[FastAPI on<br/>Container Apps]
  API --> ASK[Ask graph<br/>guard, retrieve, route,<br/>stream, verify]
  API --> CASE[Case graph<br/>parse, rules engine,<br/>memo, H1 to H4]
  ASK --> APIM[APIM AI gateway<br/>retries, failover,<br/>token limits]
  CASE --> APIM
  APIM --> AOAI[Azure OpenAI<br/>GPT-5.4 / 5.4-mini]
  ASK --> SRCH[Azure AI Search<br/>hybrid + rerank]
  CASE --> PG[(PostgreSQL<br/>checkpoints)]
  API --> BLOB[(Blob Storage<br/>evidence, audit, roles)]
  API --> KV[Key Vault]
```

- **Ask agent** (routing + reflection): input guard (PII, Prompt Shields) → understand (+ session
  memory) → exact cache → RAG pipeline → risk router → streamed generation → citation check and a
  strong-model judge → one escalation → content safety → answer.
- **Case agents** (supervisor, parallel, reflection, human-in-the-loop): parallel evidence parsers
  → rules engine (write-once outcome) → regulation and evidence-gap agents → bilingual memo with a
  verifier (at most 2 rounds) → checkpoints H1 to H4 → signed record with an audit hash. The second
  sign-off must come from a different person.
- **RAG**: hybrid BM25 + vector with RRF, filters before ranking (jurisdiction, tenant, topic,
  date in force), rerank, dedup, MMR, parent-document expansion, compression and a token budget.
  Azure AI Search, with the shipped local index as fallback.
- **Resilience**: preferred tier → other tier → alternate Foundry model → safe degraded reply, with
  first-token and total timeouts, circuit breakers and mid-stream reset. APIM owns the retries.
- **Security**: keyless on every Azure service (managed identity and Entra ID, enforced by Azure
  Policy deny rules), Entra ID sign-in (Google accounts through External ID) with server-side
  roles for the web UI, CSRF protection, tenant
  isolation, rate limits, idempotency and correlation IDs.
- **Web UI**: React, Vite, Tailwind and Base UI. Arabic and English with full RTL, light and dark,
  usable on a phone. Screens: Ask, Cases, Review, Simulator, Users and roles.

## Run it locally

No Azure needed: models are deterministic fakes, so answers are placeholders that cite the right
sources, while retrieval, routing, verification, fallback and streaming are real.

```bash
uv sync
uv run python scripts/ghidha.py            # clean caches, then lint, format, types, tests, corpus check
uv run python scripts/ghidha.py eval       # offline evals + regression gates against evals/baselines

cd apps/web && npm ci && npm run build && cd ../..
GHIDHA_ADMIN_EMAILS=you@example.com uv run uvicorn ghidha_api.main:app --reload
# open http://localhost:8000/app and use the local development sign-in as you@example.com
```

More commands:

```bash
uv run python scripts/ghidha.py golden            # 1,000-question golden eval (~6 min) + docs/evaluation-report.md
uv run python scripts/ghidha.py up                # local stack (Docker Compose)
uv run python -m evals.runners.test_report        # all tests → docs/test-report.md
uv run python -m evals.runners.retrieval_eval --ablation
uv run python -m evals.runners.answer_eval        # full agent over the golden + red-team sets
uv run python -m evals.loop.trajectory            # 35 case trajectories
uv run python -m evals.runners.agent_metrics_eval --report   # TTFT, ITL, E2E, pass^k, cost per success
uv run python scripts/make_release.py             # clean release zip (no caches, tooling or secrets)
cd apps/web && npm run dev                        # UI with hot reload on http://localhost:5173/app
```

## Testing

Everything runs under pytest, offline:

| Suite | What it covers |
|---|---|
| `tests/metrics` | every agent metric against hand-computed values |
| `tests/api` | Entra ID token checks, sessions, CSRF, roles and lock-out guards, `/ops/agent-metrics`, the UI server |
| `tests/scenarios`, `tests/adapters`, ... | the Ask and Case graphs, RAG, tools, MCP, keyless infrastructure |
| `tests/e2e` | the real UI in a browser (Playwright): sign-in, roles, streaming answers, the case workflow, Arabic RTL, phone layout |

```bash
uv run pytest                                      # all suites (browser tests need the built UI)
uv run playwright install chromium                 # once, for tests/e2e
```

## Sign-in and roles

People sign in to the web UI with Microsoft Entra ID: a work account, or with Entra External ID,
an account they create themselves (email and password, or Google). Entra proves who they are; the service decides what they may do
([ADR 0011](docs/adr/0011-web-ui-entra-id-sign-in.md)). New users have no access until an admin
grants a role, unless self sign-up gives new accounts a starting role (`GHIDHA_SIGNUP_DEFAULT_ROLES`).
Emails in `GHIDHA_ADMIN_EMAILS` are always Admin. Every account has daily and monthly token limits
that admins can change per person ([ADR 0012](docs/adr/0012-per-account-token-limits.md)). API clients keep using Entra ID
bearer tokens with app roles ([ADR 0004](docs/adr/0004-identity-entra.md)).

| Role | Can |
|---|---|
| Admin | everything, plus managing users and roles |
| QA.Senior | officer rights plus the second sign-off (H4) |
| QA.Officer | ask, open cases, approve outcomes (H3), review flagged answers |
| Importer | ask, open their own cases |
| Trainer | run the shipment simulator |
| Corpus.Admin | manage the legal corpus |
| Platform.Engineer | metrics, traces, deployments |

`azd up` creates the web UI's sign-in registration itself (`infra/modules/signin-app.bicep`, Microsoft
Graph Bicep extension): a single-tenant SPA with no secret, the deployed app's redirect page,
localhost pages outside prod, and consent for `openid profile email` only. Adding Google (an
External ID tenant): [docs/runbooks/entra-sign-in.md](docs/runbooks/entra-sign-in.md).

## Deploy to Azure

Keyless: every service uses Entra ID tokens from managed identities
([ADR 0009](docs/adr/0009-keyless-azure.md)). Needs the Azure Developer CLI 1.20 or later and
Owner (or Contributor + User Access Administrator + Resource Policy Contributor) on the
subscription.

```bash
az login
azd config set auth.useAzCliAuth true                   # one sign-in for az and azd
azd env new ghidha-dev
azd env set AZURE_LOCATION uaenorth
azd env set GHIDHA_OWNER_EMAIL you@example.com
azd env set GHIDHA_ADMIN_EMAILS you@example.com
azd up                                                  # provision + sign-in app + build + deploy
GHIDHA_USE_FAKES=false uv run python -m ghidha_adapters.ingest           # index the corpus
GHIDHA_USE_FAKES=false uv run python -m evals.runners.retrieval_eval --backend azure --gate plan
GHIDHA_USE_FAKES=false uv run python -m ghidha_adapters.ingest --move-alias  # after the eval passes
```

Model versions are pinned from the Foundry catalog. GPT-5.4 models run on `GlobalStandard`
(prompts may be processed outside the UAE; see [ADR 0003](docs/adr/0003-region-and-model-failover.md)).
For keyless deploys from GitHub Actions, run `infra/scripts/setup-github-oidc.sh <org>/<repo> dev rg-ghidha-dev`
once, then start the `deploy` workflow.

## Repository layout

```
apps/api/            FastAPI: Ask and Case endpoints, Entra ID sign-in and roles, SSE, serves the UI
apps/web/            web UI: React, Vite, Tailwind, Base UI (EN/AR, RTL)
packages/metrics/    agent_metrics: reusable, framework-agnostic agent evaluation metrics (stdlib only)
packages/domain/     rules engine, router, budgets, rule pack (no I/O)
packages/agents/     Ask and Case graphs, guards, fallback chain, versioned prompts, tools
packages/rag/        Arabic normalisation, glossary, chunking, index schema, retrieval
packages/ports/      interfaces, models, fakes
packages/adapters/   Azure OpenAI via APIM, AI Search, Content Safety, Blob, PostgreSQL, settings
data/sources/        GCC food-law profiles (JSON, with schema and verification log)
corpus/              versioned corpus builds
evals/               golden and red-team datasets, runners, baselines, committed evidence
infra/               Bicep (15 modules), APIM policy, keyless policies, azd parameters
docs/                ADRs, runbooks, evaluation and test reports, traceability
```

## Documentation

- [AI engineering guide](docs/ai-engineering.md): harness, context, tools, memory, guardrails, evals, tracing
- [Production concepts](docs/production-concepts.md): how each architecture concept maps to Azure, code and tests
- [Evaluation report](docs/evaluation-report.md), [agent metrics report](docs/agent-metrics-report.md) and [test report](docs/test-report.md)
- [agent_metrics](packages/metrics/README.md): the reusable metrics package, usable from any agent project
- [How it was built](docs/agentic-lifecycle.md), phase by phase, including what broke
- [Architecture decisions](docs/adr/) and [runbooks](docs/runbooks/)

## Not done yet

- v1 rule pack (85 rules): not in this repo yet. Put the JSON rule files in `data/sources/guardrails/`
  (the path `GHIDHA_RULE_PACK_DIR` reads) and add that folder back to the Dockerfile. Until then
  every answer carries the `rule_pack_missing` notice.
- Live evals (answer quality, judge calibration, load test) need the subscription.
- The golden set and the 48-question retrieval seed are not yet labelled by native Arabic-speaking QA staff.
- The web UI role store is one JSON document in Blob Storage; it moves to PostgreSQL in Phase 3.
- Phase 2+: Arabic primary legal texts with Document Intelligence OCR, ingestion job on Container
  Apps, Redis cache, private networking and Front Door.
