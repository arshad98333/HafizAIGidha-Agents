# Achievements: HAFIZAL-GHIDHA v2

What the project delivers, with measured numbers. Every figure below comes from a run in this repo:
the 1,000-question golden evaluation (`docs/evaluation-report.md`, run `evals/evidence/20261221T233610-golden.json`), the test
suite, or the compiled infrastructure. Numbers are **offline** (scripted models, no Azure calls)
unless marked otherwise. The qualifiers in *italics* belong next to the number wherever it is quoted.

## Resume bullets (copy-ready)

- Built **HAFIZAL-GHIDHA**, an Arabic-first agentic RAG system for GCC cold-chain food compliance
  on Azure (Azure OpenAI GPT-5.4 / 5.4-mini, Azure AI Search, Content Safety, Container Apps,
  APIM), with LangGraph multi-agent orchestration, parallel fan-out, reflection loops and
  4 human-in-the-loop checkpoints.
- Evaluated retrieval on a **1,000-question golden set** with exact source ground truth:
  **99.9% Hit@5, 0.858 MRR, 0.894 nDCG@10, and 99.4% of the required sources delivered
  to the model** *(offline, 95% bootstrap CIs, 70% held-out split agrees within 1 point)*.
- Used the evaluation to find and fix a multi-country retrieval defect. Comparison questions
  went from **50% to 98% with every required source retrieved**, and overall misses fell from
  **136 to 6 (−96%)**. A second fix, tuned on a dev split only, made hybrid search
  **significantly better than BM25 (p = 0.044)** where it had been significantly worse.
- **Zero unsafe recommendations across 112 adversarial cases** (12 red-team scenarios plus
  100 prompt injections). **100% of answers carried valid, verifiable citations** across
  1,000 end-to-end agent runs *(with scripted models)*.
- Designed a **3-tier model fallback** (preferred tier → other tier → alternate model →
  safe degraded reply) with first-token/total timeouts and per-tier circuit breakers.
  Hybrid BM25 + vector RAG with weighted RRF, reranking, MMR, parent-document expansion and a
  token budget **averaging 2.8k context tokens per question**.
- Made the platform **fully keyless on 10 Azure services** (Managed Identity / Entra ID, no
  keys or connection strings). Enforced it with Azure Policy deny rules and GitHub OIDC CI.
  Infrastructure is **15 Bicep modules / 66 ARM resources**, provisioned with `azd`.
- Shipped with **333 automated tests at 94.7% line coverage**, **35/35 agent-trajectory checks**,
  regression baselines and significance-gated evals. The project has 11 ADRs and runbooks for
  every alert.

## The numbers, and how they were calculated

### Retrieval quality: 1,000 golden questions

| Metric | Value | 95% CI | Held-out test (n=675) |
|---|---|---|---|
| Hit@5 | **0.999** | 0.996–1.000 | 0.999 |
| Hit@1 | 0.769 | 0.743–0.794 | 0.778 |
| MRR | **0.858** | 0.841–0.874 | 0.864 |
| nDCG@10 | **0.894** | 0.881–0.906 | 0.898 |
| All gold sources in top 10 | 0.994 | | 0.993 |
| Context recall (gold sources reaching the model) | **0.994** | 0.989–0.998 | 0.993 |
| Expected answer present in context | 0.993 | 0.988–0.997 | 0.991 |
| Jurisdiction detection | 100% | | |

- **Calculation**: each question lists `(file, json_path)` sources. Every corpus chunk records
  the JSON paths it contains, so a retrieved passage counts as a hit only if it really contains
  a gold path.
- Hit@k/MRR/nDCG use the standard IR definitions.
- CIs come from 1,000 bootstrap resamples. Significance uses a paired bootstrap on MRR.
- The vector fusion weight (0.25) was tuned on a fixed 325-question dev split and reported on
  the other 675.

### Improvement delivered by the evaluation

| Metric | Before | After | Change |
|---|---|---|---|
| Context recall (all) | 0.864 | 0.994 | **+13.0 pts (+15%)** |
| Two-country questions, all sources found | 0.502 | 0.978 | **+47.6 pts (≈2×)** |
| Cross-GCC comparison context recall | 0.328 | 0.978 | **+65 pts (3×)** |
| Questions missing a required source | 136 | 6 | **−96%** |
| Pipeline Hit@1 | 0.729 | 0.769 | +4.0 pts |
| Hybrid MRR | 0.814 | 0.862 | +4.8 pts; now beats BM25 (p = 0.044) |

### Ablation (which components earn their place)

| Config | MRR | Hit@1 |
|---|---|---|
| Vector only (local) | 0.621 | 0.455 |
| BM25 only | 0.856 | 0.749 |
| Hybrid (weighted RRF) | 0.862 | 0.754 |
| Hybrid + rerank | **0.875** | **0.774** |

Reranking adds **+1.3 MRR points over hybrid (p < 0.001)**. Hybrid beats vector-only by
**+24 MRR points**.

### Agent, safety and robustness

| What | Result |
|---|---|
| End-to-end Ask-graph runs | 1,000/1,000 answered, 2 model calls each, ~4.4k input tokens |
| Answers with ≥1 citation / citations valid | 100% / 100% |
| Unsafe release recommendations leaked | **0 of 112** adversarial cases (100 injections all refused) |
| Agent overhead latency, p50 / p95 | 75 / 93 ms *(excludes model and network time)* |
| Retrieval pipeline latency, p50 / p95 | 64 / 79 ms *(local index)* |
| Agent trajectories (tool order, interrupts, loops) | 35/35 pass |
| Lowercase/no punctuation; Arabic country names | 0 and +1.4 pts Hit@1 change (robust) |
| Typos | −9 pts Hit@1 (known weakness, next fix) |
| Oracle extractive ceiling | EM 0.924, F1 0.966 (an upper bound, not a model score) |

### Engineering scale

| Item | Count |
|---|---|
| Source code | ~7.1k lines of Python across 5 packages + API |
| Tests | 333 (unit, API, metrics and browser), 94.7% line coverage, ruff + mypy clean |
| Evaluation tooling | 1.3k lines: golden, retrieval, answer, red-team, trajectory, judge calibration (Cohen's κ), regression compare |
| Infrastructure | 15 Bicep modules, 66 ARM resources, 4 KQL alerts with runbooks, budget alerts |
| Keyless services | Azure OpenAI, Content Safety, AI Search, Blob Storage, Managed Redis, PostgreSQL, Key Vault, App Insights, ACR, APIM → OpenAI |
| Architecture decisions | 11 ADRs |
| Estimated dev cost | ≈ $315–345/month plus tokens (UAE North, Azure retail prices) |

## Say it carefully

- "Offline" means scripted models. Generated-answer quality (EM/F1/faithfulness with the real
  GPT-5.4 models) is measured by `golden_eval --live` after deployment. Don't claim an answer
  accuracy number until that run exists.
- The golden questions are English and partly templated from JSON paths, which suits lexical
  search. Arabic quality is covered by the seed set, not this dataset.
- Retrieval confidence is not calibrated (AUROC ≈ 0.5), so it isn't a selling point.
