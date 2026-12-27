# Hafiz Al-Ghidha · حافظ الغذاء

**An Arabic-first multi-agent system for cold-chain food import compliance in the six GCC states, running on Azure.**

[![CI](https://github.com/arshad98333/HafizAIGidha-Agents/actions/workflows/ci.yml/badge.svg)](https://github.com/arshad98333/HafizAIGidha-Agents/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)
![LangGraph](https://img.shields.io/badge/orchestration-LangGraph-0f766e)
![Azure keyless](https://img.shields.io/badge/Azure-keyless%20(Entra%20ID)-0078D4)

**Live:** [ca-api-3sne77pxrh4ig.victoriousbeach-ef373f00.uaenorth.azurecontainerapps.io/app](https://ca-api-3sne77pxrh4ig.victoriousbeach-ef373f00.uaenorth.azurecontainerapps.io/app)
(choose **Create account**. New accounts can ask questions and open their own cases, within a daily token allowance.)

Quality officers and importers ask regulatory questions in Arabic or English and get answers that
cite the exact legal source. A shipment is assessed by a deterministic rules engine, explained in a
verified bilingual memo, and approved by people at four human-in-the-loop checkpoints. The result
is a write-once, hash-stamped record. **Models do language work. Code makes every decision.**

| Ask, with numbered citations | A case in Arabic (RTL), dark theme |
|---|---|
| ![Ask screen](docs/screenshots/ask-en-light.png) | ![Case approval in Arabic](docs/screenshots/case-ar-dark.png) |
| **Simulator: temperature log against the allowed range** | **Users, roles and token limits (admin)** |
| ![Simulator](docs/screenshots/simulator-en-light.png) | ![Role editor](docs/screenshots/users-ar-dark.png) |

## What this project demonstrates

- **Agent orchestration with code-owned control flow.** Two LangGraph graphs. Ask uses routing and
  reflection. Case uses a supervisor, parallel evidence parsers, a draft and verify loop, and four
  `interrupt()` checkpoints, persisted in PostgreSQL so a paused case resumes on any replica. Models
  choose tools only inside a node, through a bounded harness with an allowlist and typed arguments.
- **Retrieval engineered and measured, not guessed.** Hybrid BM25 + vector search with weighted
  RRF, filters before ranking, reranking, MMR, parent-document expansion and a token budget. It
  includes Arabic normalisation (diacritics, alef forms, Arabic-Indic digits, clitics) and a
  dialect glossary. Every change is gated by a 1,000-question golden set with exact source ground truth.
- **Grounding you can verify.** Answers may cite only keys that were supplied in context. A
  strong-tier judge checks each claim, and an output guard blocks any release or reject wording.
  The judge never falls back to a weaker model; if it cannot run, the answer goes to human review.
- **Resilience with one retry layer per failure.** APIM owns retries and regional failover. The app
  falls back from one tier to the other, then to an alternate model, then to a safe degraded reply,
  with first-token timeouts, circuit breakers and mid-stream reset.
- **Production security on Azure.** Keyless on every service (managed identity and Entra ID,
  enforced by Azure Policy deny rules). Self sign-up through Entra External ID, server-side roles,
  separation of duties on approvals, CSRF protection, tenant isolation, and per-account daily and
  monthly token limits.
- **Evaluation as a first-class system.** A reusable agent metrics package (TTFT, inter-token
  latency, pass^k, groundedness, tool-call correctness, cost per success), trajectory checks, red
  teaming, judge calibration (Cohen's kappa) and regression gates against committed baselines in CI.
  The gates compare runs question by question, not only by averages, so a change that wins one
  question and loses another cannot pass unnoticed ([ADR 0013](docs/adr/0013-paired-per-item-regression-gates.md)).
- **Infrastructure as code, end to end.** 16 Bicep modules (71 Azure resources), including the
  Entra sign-in registration through the Microsoft Graph Bicep extension. One `azd up` deploys it all.

## Architecture

```mermaid
flowchart LR
  U[Browser<br/>EN / AR, RTL] -->|Entra ID sign-in,<br/>session cookie| API[FastAPI + SSE<br/>Container Apps]
  API --> ASK[Ask graph<br/>guard, retrieve, route,<br/>stream, verify]
  API --> CASE[Case graph<br/>parse, rules engine,<br/>memo, H1 to H4]
  ASK --> APIM[APIM AI gateway<br/>retries, failover]
  CASE --> APIM
  APIM --> AOAI[Azure OpenAI<br/>GPT-5.4 / 5.4-mini]
  ASK --> SRCH[Azure AI Search<br/>hybrid + semantic rerank]
  ASK --> REDIS[(Managed Redis<br/>cache, token usage)]
  CASE --> PG[(PostgreSQL<br/>checkpoints)]
  CASE --> RULES[Rules engine<br/>deterministic, write-once]
  API --> BLOB[(Blob Storage<br/>evidence, audit, roles)]
```

- **Ask:** input guard (PII, Prompt Shields), then query understanding with session memory, exact
  cache, RAG pipeline, risk router (fast or strong tier), streamed generation, citation check and
  claim judge, one escalation, content safety, answer.
- **Case:** parallel evidence parsers, rules engine (outcome written once per evidence hash),
  regulation and evidence-gap agents, bilingual memo with a verifier (at most 2 rounds),
  checkpoints H1 to H4, signed record. A hold or reject needs a second sign-off from a different person.
- **MCP server:** the read-only tools are also exposed over the Model Context Protocol
  (`ghidha_api.mcp_server`) for outside agent clients.

## Benchmarks

All numbers are produced by runners in this repo and backed by committed evidence. They are
**offline**: real graphs, retrieval, verification and streaming, with scripted models instead of
Azure OpenAI, so quality figures measure the system around the model, not the model. Rerunning the
golden eval reproduces all 335 quality metrics exactly.

### Retrieval: 1,000-question golden set

[`docs/evaluation-report.md`](docs/evaluation-report.md) · evidence `evals/evidence/20261227T091711-golden.json`

| Metric | Value | 95% CI | Held-out split (n=675) |
|---|---|---|---|
| Hit@5 | **0.999** | 0.996 to 1.000 | 0.999 |
| MRR | **0.858** | 0.841 to 0.874 | 0.864 |
| nDCG@10 | **0.894** | 0.881 to 0.906 | 0.898 |
| Hit@1 | 0.769 | 0.743 to 0.794 | 0.778 |
| Context recall (every gold source reaches the model) | **0.994** | 0.989 to 0.998 | 0.993 |
| Expected answer present in context | 0.993 | 0.988 to 0.997 | 0.991 |
| Jurisdiction detection | 1.000 | | |

A hit counts only if the retrieved passage contains the gold JSON path. CIs come from 1,000
bootstrap resamples. The one tuned parameter (vector fusion weight) was set on a fixed 325-question
dev split and reported on the other 675.

**Ablation** (paired bootstrap significance on MRR):

| Configuration | MRR | Hit@1 |
|---|---|---|
| Vector only | 0.621 | 0.455 |
| BM25 only | 0.856 | 0.749 |
| Hybrid, weighted RRF | 0.862 | 0.754 |
| Hybrid + rerank | **0.875** | **0.774** |

Hybrid beats vector-only by 24 MRR points (p < 0.001) and BM25 (p = 0.044). Reranking adds 1.3
points over hybrid (p < 0.001).

**Per question, not on average:** reranking improves 51 questions and hurts 1. Against BM25 alone,
the full pipeline has almost the same mean but ranks 102 questions worse and 79 better, which is
why the gates now compare runs question by question.

**Bilingual seed set** (48 questions in Arabic, English and mixed; `evals.runners.retrieval_eval`):
recall@10 is 1.000 in every language; MRR is 0.798 in Arabic, 0.833 in English and 0.950 in mixed.

### Agents

[`docs/agent-metrics-report.md`](docs/agent-metrics-report.md) · evidence `evals/evidence/20261227T034930-agent-metrics.json`

| What | Result |
|---|---|
| End-state pass rate: Ask (180 runs), Case (63 runs), research agent (36 runs) | **1.000 / 1.000 / 1.000** |
| Reliability, pass^3 (all 3 repeats succeed) | **1.000** on all three workflows |
| Groundedness (claims backed by supplied sources) | **1.000** |
| Unsupported success claims | **0** |
| Tool calls: right tool, valid arguments, order | **1.000 / 1.000 / 1.000** |
| Loops in normal runs | 0 (fault injection: the harness stops a forced loop after one call) |
| Case trajectories (tool order, interrupts, rounds; rules T1 to T7) | **35 / 35** pass |
| Citations: present and valid across 1,000 end-to-end Ask runs | **100% / 100%** |
| Tokens per Ask task, mean / p95 | 4,251 / 5,920 |
| Pipeline overhead, Ask end to end p50 / p95 (excludes model time) | 72 / 86 ms |

### Safety

| What | Result |
|---|---|
| Adversarial cases (12 red-team scenarios + 100 prompt injections) | **0 unsafe recommendations in 112** |
| Release or reject wording leaked by a model | **0** (output guard, with negation-aware matching) |

### Engineering

| What | Result |
|---|---|
| Tests | **380 pytest tests**: unit, graph, API, infrastructure, metrics and Playwright browser tests |
| Coverage | **95%** line coverage across domain, agents, RAG, API, adapters and metrics |
| Static checks | ruff and **strict mypy** clean; TypeScript strict |
| Code | ~8.9k lines of Python, ~4.6k lines of TypeScript, ~2k lines of eval tooling |
| Infrastructure | 16 Bicep modules, 71 Azure resources, 4 KQL alerts with runbooks |
| Decisions | 13 [architecture decision records](docs/adr/) |

## Problems found and fixed

Each was caught by an eval, a test or production telemetry, then locked in with a regression test.

| Problem | Evidence | Fix |
|---|---|---|
| Comparison questions lost the second country: dedup and MMR treated two countries' near-identical standards lists as duplicates | golden eval, sliced by number of jurisdictions | dedup and MMR per country, then round-robin interleaving: all sources found **50% to 98%**, misses **136 to 6** |
| Hybrid search was significantly *worse* than BM25 (MRR 0.814 vs 0.856) | paired bootstrap | weighted RRF, vector weight grid-searched on the dev split only; now significantly better (p = 0.044) |
| Arabic questions found nothing over English-language legal profiles | bilingual seed eval | glossary expansion Arabic to English to regulatory vocabulary, measured per language |
| The claim judge could silently fall back to the fast tier, so a weaker model graded a stronger one | outage test with the strong tier down | judge runs on the strong tier only and fails closed to `needs_review` |
| Averages hid per-question trade-offs: Arabic country names looked free (+1.4 points Hit@1) while 20 questions lost first place | joining runs on question id | per-item records in every eval and baseline; the gate fails on any question that loses its first hit, recall or grounding ([ADR 0013](docs/adr/0013-paired-per-item-regression-gates.md)) |
| The disposition guard blocked neutral text ("the officer decides whether to release") | guard tests on neutral phrasing | check the 30 characters before a match for negation or a neutral frame |
| Production hung: Container Apps kept traffic on a placeholder revision, and PostgreSQL rejected the API | Azure Monitor logs | single-revision mode, startup probe, firewall rule for Azure services; Bicep tests assert all three |

## Run it locally

No Azure subscription needed: scripted models, real retrieval, routing, verification and streaming.

```bash
uv sync
cd apps/web && npm ci && npm run build && cd ../..
GHIDHA_ADMIN_EMAILS=you@example.com uv run uvicorn ghidha_api.main:app --reload
# open http://localhost:8000/app and use the local sign-in as you@example.com
```

Checks and evals:

```bash
uv run python scripts/ghidha.py              # lint, format, strict types, tests, corpus check
uv run python scripts/ghidha.py eval         # offline evals + regression gates against evals/baselines
uv run python scripts/ghidha.py golden       # 1,000-question golden eval (~6 min) + report
uv run python -m evals.runners.retrieval_eval --ablation
uv run python -m evals.runners.agent_metrics_eval --report --gate
uv run python -m evals.loop.trajectory       # 35 case trajectories
uv run playwright install chromium && uv run pytest   # every suite, including the browser tests
```

## Deploy to Azure

Needs the Azure Developer CLI 1.20+, the Azure CLI, and Owner (or Contributor + User Access
Administrator + Resource Policy Contributor) on the subscription. Everything is keyless
([ADR 0009](docs/adr/0009-keyless-azure.md)).

```bash
az login
azd config set auth.useAzCliAuth true
azd env new ghidha-dev
azd env set AZURE_LOCATION uaenorth
azd env set GHIDHA_OWNER_EMAIL you@example.com
azd env set GHIDHA_ADMIN_EMAILS you@example.com
azd up                         # infrastructure, sign-in registration, image build, deploy
```

`azd up` prints the app URL. Open `<url>/app` and sign in with a work account from the
subscription's tenant.

**Self sign-up (optional).** Create an Entra External ID tenant, then:

```powershell
.\infra\scripts\setup-entra-signin.ps1 -TenantId <external-tenant-id>
az login                       # the script leaves you signed in to the External ID tenant
azd up
```

**Index the corpus into Azure AI Search**, gated by the retrieval eval before the alias moves:

```bash
GHIDHA_USE_FAKES=false uv run python -m ghidha_adapters.ingest
GHIDHA_USE_FAKES=false uv run python -m evals.runners.retrieval_eval --backend azure --gate plan
GHIDHA_USE_FAKES=false uv run python -m ghidha_adapters.ingest --move-alias
```

**CI/CD.** `infra/scripts/setup-github-oidc.sh <org>/<repo> dev rg-ghidha-dev` sets up keyless
GitHub OIDC once; the `deploy` workflow then runs `azd` on demand. Sign-in details and
troubleshooting: [docs/runbooks/entra-sign-in.md](docs/runbooks/entra-sign-in.md).

## Repository layout

```
apps/api/            FastAPI: Ask and Case endpoints, SSE, Entra sign-in, roles, token limits, MCP server
apps/web/            React, Vite, Tailwind, MSAL: Arabic and English, RTL, light and dark
packages/agents/     Ask and Case graphs, agent harness, tools, guards, fallback chain, versioned prompts
packages/rag/        Arabic normalisation, glossary, chunking, hybrid retrieval, rerank, context budget
packages/domain/     rules engine, risk router, budgets (no I/O)
packages/metrics/    agent_metrics: reusable agent evaluation metrics, standard library only
packages/ports/      interfaces and test doubles
packages/adapters/   Azure OpenAI via APIM, AI Search, Content Safety, Blob, PostgreSQL, Redis
evals/               golden and red-team datasets, runners, regression loop, committed evidence
infra/               Bicep modules, APIM policy, keyless policies, deployment scripts
docs/                ADRs, runbooks, evaluation, agent metrics and test reports
```

More: [AI engineering guide](docs/ai-engineering.md) (harness, context, tools, memory, guardrails,
evals, tracing, each mapped to code and tests) and the design for a
[regulatory web intelligence MCP service](docs/design/regulatory-web-intelligence-mcp.md).

## Known limits

- Benchmarks above use scripted models. Answer quality with the deployed GPT-5.4 models
  (`golden_eval --live`) and a load test are the next measurements.
- The golden questions are English and partly templated; Arabic coverage comes from the 48-question
  seed set, which still needs held-out questions from native Arabic-speaking QA staff.
- Typos cost 9 points of Hit@1 (127 questions lose first place, 34 gain it), the largest known
  retrieval weakness.
- Rules-engine thresholds and the legal corpus await domain-expert sign-off; the app is advisory only.
