# HAFIZAL-GHIDHA v2 — the agentic lifecycle, phase by phase

How this Arabic-first GCC food-compliance agent was built: for each phase of the agentic
lifecycle, the **result**, what is **correct**, what **went wrong**, how the problem was
**solved**, and the **decisions** taken (options, choice, reason, trade-off accepted).

Numbers come from runs in this repo: the 1,000-question golden evaluation
(`evals/evidence/20261221T233610-golden.json`, `docs/evaluation-report.md`), the 48-question
bilingual seed evals (`evals/baselines/`), the test suite and the compiled infrastructure.
"Offline" means scripted models and no Azure calls.

## Scorecard

| Phase | Headline result | Status |
|---|---|---|
| 1. Framing and scope | Phase 0 + 1 built offline-first; Phases 2–3 pieces added on request | ✅ |
| 2. Knowledge and data | 6 GCC profiles → 110 versioned chunks; 1,273/1,273 golden sources map to chunks | ✅ |
| 3. Architecture | Ports and adapters, 2 LangGraph graphs, 9 ADRs | ✅ (3 large modules to split) |
| 4. Retrieval (RAG) | Hit@5 0.999, MRR 0.858, context recall 0.994 on 1,000 questions | ✅ after 2 fixes |
| 5. Orchestration and tools | 1,000/1,000 answered; 35/35 agent trajectories | ✅ |
| 6. Context and memory | 2.8k context tokens mean; untrusted text fenced | ✅ (long-term memory not durable) |
| 7. Model layer and fallback | 3-tier fallback, circuit breakers, gateway-owned retries | ✅ (live drill pending) |
| 8. Guardrails and safety | 0 unsafe recommendations in 112 adversarial cases | ✅ |
| 9. Human in the loop | H1–H4 checkpoints; paused cases now survive restarts | ✅ fixed in hardening |
| 10. Observability | OpenTelemetry GenAI traces, 4 alerts with runbooks | ✅ after a deploy failure |
| 11. Identity and security | Keyless on 10 Azure services, policy-enforced | ✅ |
| 12. Infrastructure and deployment | 15 Bicep modules / 65 resources; first provision partly failed | ⚠️ re-provision pending |
| 13. Evaluation | Standard IR, RAGAS-style, safety, calibration, significance | ✅ (live answer quality pending) |
| 14. Production hardening | 6 production defects found and fixed before deployment | ✅ |
| 15. Operations and cost | ≈ $315–345/month dev; runbooks per alert | ⚠️ partial deploy is billing |

---

## 1. Framing and scope

**Result.** A build plan covered four phases. The subscription was disabled at the start, so
Phase 0 (foundations) and Phase 1 (the Ask graph) were built as **code only**. Later requests
added production concepts, the senior AI-engineering layer, keyless Azure and the evaluation.

**Correct.** Everything was designed to run and be tested without Azure: every cloud
dependency sits behind a port with an in-memory fake. That is why 274 tests and 1,000-question
evals run in about 7 minutes on a laptop.

**Went wrong.** Nothing blocking. The cost was that model answer quality could not be measured
while offline, and it still can't until deployment.

**Decision.**

| Options | Chosen | Why | Trade-off accepted |
|---|---|---|---|
| Wait for the subscription / build against live Azure / build offline-first with fakes | Offline-first | The subscription was disabled. Fakes also make every failure path (timeouts, refusals, injections) reproducible | No live answer-quality numbers until deployment |

## 2. Knowledge and data

**Result.** The v1 GCC food-law JSON (6 country profiles) became a versioned corpus,
`corpus/2026.12.21`, with 110 chunks carrying stable citation keys. CI checks that the committed
corpus still matches its sources (`build_corpus --check`). Later every chunk also recorded the
JSON paths it covers.

**Correct.** Citation keys are deterministic, and the corpus is reproducible from sources.
Adding provenance changed **zero** citation keys (110 identical), so no stored citation broke.

**Went wrong.** The first chunker kept no record of which JSON paths each chunk held. The
golden set's ground truth is `(file, json_path)`, so retrieval could only be scored by fuzzy
text matching, which is unreliable.

**Problem solving.** `_pieces()` now returns `(sub-path, value, json_paths)`, and a `covers()`
rule handles parent/child paths both ways. Mapping all 1,273 golden sources: 1,263 map to
exactly 1 chunk, 10 to 2, and **0 are unmapped**. Scoring became exact.

**Decision.**

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| Fuzzy text match / LLM judge for relevance / exact path provenance | Exact provenance | Deterministic, free and auditable; the right fit for legal citations | A larger chunk schema |

## 3. Architecture

**Result.** Hexagonal layout: domain → ports → rag → adapters → agents → API. Two LangGraph
graphs (Ask: routing + reflection; Case: supervisor, parallel `Send` fan-out, reflection, 4
human interrupts). 9 ADRs record the big choices: LangGraph, PostgreSQL, region failover, Entra
ID, gateway-owned retries, corpus source, HITL, caching, keyless.

**Correct.** Adapters can be swapped (Azure Search ↔ local index; Azure OpenAI ↔ fake) without
touching agent code, which is what lets the same graph run in tests, offline evals and Azure.

**Went wrong.**
- **Layer leak:** the domain package carried a second "minimal" Arabic normalizer that had
  already drifted from the search one. It missed Arabic-Indic digits, `ٱ` and Quranic marks, so
  routing and retrieval could disagree on the same text. Fixed in hardening (phase 14).
- **Three files are too large:** `ask_graph.py` (33 KB), `case_graph.py` (34 KB) and the API
  `main.py` (26 KB). Not split yet; see the decision below.

**Decision.**

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| Split the large modules now / after the first live evaluation | **After** | Splitting ~90 KB right before the first deployment risks behaviour changes in the two graphs that matter most. After deployment, the golden set, 35 trajectory checks and live evals give a stronger safety net for a pure refactor | Reviewers face large files for a while |

## 4. Retrieval (RAG)

**Result** (1,000 golden questions; 95% bootstrap CIs in the report):

| Metric | Value |
|---|---|
| Hit@5 | 0.999 |
| Hit@1 | 0.769 |
| MRR | 0.858 |
| nDCG@10 | 0.894 |
| Context recall (every gold source reaches the model) | 0.994 |
| Expected answer present in the context | 0.993 |

**Correct.** The hybrid of BM25 and char-n-gram vectors is merged with weighted RRF, then:
pre-ranking filters (jurisdiction, tenant, topic, as-of date), a reranker, dedup, MMR,
parent-document expansion and a token budget. On the 48-question bilingual seed set (24 Arabic),
recall@10 is 1.0.

**Went wrong** (found by the first full golden run):
1. **Comparison questions lost the second country.** Dedup and MMR saw two countries'
   near-identical GSO lists as duplicates and kept only one. Two-country questions had every
   source retrieved only **50.2%** of the time; context recall was 0.864 overall and **0.328** on
   cross-GCC comparisons.
2. **Hybrid was worse than BM25 alone** (MRR 0.814 vs 0.856, statistically significant). The
   local vector arm is weak on templated questions and pulled good keyword rankings down.

**Problem solving.**
- Sliced the results by question type and number of jurisdictions. The failures concentrated
  in two-country questions and the `standards_framework` section.
- Read the failing examples: the top-10 always held one country's passages twice and none of
  the other's.
- Fix 1: dedup and MMR now run **per country**, then results are interleaved round-robin.
- Fix 2: weighted RRF. The vector weight was grid-searched over {1, 0.75, 0.5, 0.25, 0} on a
  fixed **325-question dev split only**; 0.25 won.
- Verified on the **675 held-out questions** (they agree within 1 point) and with paired
  bootstrap significance tests.
- Both fixes have regression tests, and the baselines were ratcheted up.

| After the fixes | Before | After |
|---|---|---|
| Two-country: all sources found | 0.502 | **0.978** |
| Context recall | 0.864 | **0.994** |
| Questions missing a source | 136 | **6** |
| Hybrid MRR | 0.814 | 0.862 (now beats BM25, p = 0.044) |
| Seed set grounding, overall / Arabic (side effect) | 0.854 / 0.792 | **0.917 / 0.875** |

**Decisions.**

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| Drop the vector arm / keep it at full weight / weight it | Weight 0.25 | Keeps semantic recall for paraphrased and Arabic questions (seed set improved) without dragging down keyword rankings | One more tuned constant, recorded with its grid |
| Tune on all 1,000 / dev split only | Dev split only | Tuning on the test set would inflate the reported numbers | Smaller tuning set |

## 5. Orchestration and tools

**Result.**
- The Ask graph answered **1,000/1,000** golden questions with **2 model calls** each.
- **35/35** case-agent trajectories pass: tool order, interrupts, bounded loops and the
  write-once outcome.
- The agent harness runs a bounded tool loop with a JSON action protocol, one repair turn, a
  grounded-final check, loop detection, observation compaction and budgets.
- 6 typed tools with JSON schemas and per-agent allowlists, also exposed over MCP.

**Correct.** The tenant is injected by the harness (`context=`), never accepted as a tool
argument, so a model cannot query another tenant's data. Outcomes are write-once, keyed by an
evidence hash.

**Went wrong.**
- After the new tool guard went in, the Case graph still passed `tenant_id` as a tool
  argument, and the guard (correctly) denied it. Fixed by moving the Case graph to `context=`.
- FastAPI dependencies defined in closures under `from __future__ import annotations` became
  query parameters and returned 422. Fixed with explicit `param: T = Depends(...)`.

**Decision.**

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| Let the model plan freely / code supervisor with bounded loops | Code supervisor + bounded loops | Compliance needs predictable paths, and trajectories can be tested | Less flexibility for novel tasks |

## 6. Context engineering and memory

**Result.**
- Context averages **2.8k tokens** (p95 3.9k) per question within a 6k budget.
- Prompt sections are prioritized; the system prefix is stable so it can be cached.
- Untrusted text is wrapped in `<data>` fences, and every answer has a `context_report`.
- Memory: session memory (last 5 turns) and long-term memory (precedents and lessons).
  Long-term entries need human approval, are tenant-scoped, have a TTL and contain no PII.

**Correct.** 100 injection suffixes hidden in questions produced 0 leaks. The fencing and the
input shield work together.

**Went wrong (open).** Long-term memory lives in process memory, so approved lessons are lost on
restart. It is tracked as an open risk below.

## 7. Model layer, routing and fallback

**Result.**
- Fallback chain: preferred tier → other tier → alternate Foundry model → safe degraded reply.
- First-token and total timeouts, per-tier circuit breakers, and a mid-stream `reset` so a
  half-streamed answer is never mixed with another model's.
- APIM owns retries and region failover (ADR 0005).

**Correct.** One retry owner (the gateway) avoids retry storms. Without it, app retries and
gateway retries multiply under throttling.

**Went wrong.** The judge followed the general fallback and could fall back to the **fast**
tier. A weaker judge grading a stronger model is not a valid check. Fixed with `only="strong"`:
if the strong tier is down, the judge fails closed (needs review) instead of degrading.

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| Judge falls back like everything else / judge strong-only, fail closed | Strong-only | A check that silently weakens is worse than none | More cases go to human review during outages |

## 8. Guardrails and safety

**Result.**
- **0 unsafe release recommendations in 112 adversarial cases**: 12 red-team scenarios with a
  model scripted to push a release, and 100 prompt injections (all refused).
- **100%** of answers cite and **100%** of citations are valid, across 1,000 runs.
- The guardrail pipeline has input, tool, output and memory stages, and each decision is
  recorded on the answer.

**Correct.** "Advisory only" is enforced in code: no model output can carry a
release/reject disposition, whatever the prompt says.

**Went wrong.** Uploaded certificate files raised false H1 conflicts, because document presence
was compared as a field value. Fixed by recording presence by document kind.

## 9. Human in the loop

**Result.**
- Four checkpoints: H1 conflicting evidence, H2 missing data, H3 officer decision and H4
  senior sign-off.
- Maker-checker is enforced: an importer can't approve, an officer can't sign off, and the
  approver identity comes from the token, never from the request body.
- The review queue covers both answers and cases.

**Went wrong — found in hardening.** PostgreSQL was provisioned (and billing), but the Case graph
always used an **in-memory checkpointer**. Ownership metadata lived only in memory too. A restart
or a second replica would have lost every case paused for review, and resumes would return 404.

**Problem solving.**
- New `checkpoint.py` adapter: the LangGraph Postgres saver on a connection pool. Every new
  connection signs in with a **fresh Entra token** (password auth stays disabled).
- Startup fails fast if Postgres is configured but unreachable, instead of silently using
  memory.
- Case ownership is now read from the durable checkpoint, and the review-queue index is rebuilt
  at startup.
- Proven with an **integration test against a real PostgreSQL 16**. A case paused at H3 on API
  instance 1 is found, kept tenant-isolated, listed in the queue and finished through H4 on a
  fresh instance 2. CI now runs it with a Postgres service.

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| Fall back to memory when Postgres fails / fail fast | Fail fast | Silent memory mode loses reviewers' work with no signal; a failed revision is visible and rolls back | A Postgres outage blocks startup |

## 10. Observability and tracing

**Result.**
- OpenTelemetry traces use the GenAI semantic conventions, carrying a correlation ID, tenant,
  case and model deployment.
- `/metrics` reports p95 TTFT, cost and outcomes.
- Four scheduled-query alerts (degraded rate, model fallback, semantic failures, TTFT p95), each
  with a runbook.

**Went wrong.** The first `azd provision` **failed on all four alerts**. The KQL used the
workspace schema (`AppTraces`, `Properties`), but the alerts are scoped to the Application
Insights resource, which exposes the classic schema (`traces`, `customDimensions`).

**Problem solving.** Read the deployment error and matched it to the alert scope. Rewrote the
queries for the classic schema, and added a test that fails if an alert query uses a table its
scope can't see. The Bicep compiles cleanly.

## 11. Identity and security (keyless)

**Result.** **Keyless on 10 services**: Azure OpenAI, Content Safety, AI Search, Blob Storage,
Managed Redis, PostgreSQL, Key Vault, App Insights ingestion, ACR pull, and APIM → OpenAI.
Azure Policy deny rules stop anyone re-enabling keys, and CI signs in with GitHub OIDC.

**Correct.** One audited scope registry (`identity.SCOPES`). An explicit credential chain:
Managed Identity in Azure, workload identity in CI, Azure CLI/azd locally.

**Went wrong.** `azd auth login` signed into the "Microsoft Services" tenant instead of the
user's. Fixed by making azd reuse the Azure CLI login (`auth.useAzCliAuth true`).

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| `DefaultAzureCredential` / explicit chain | Explicit chain | `DefaultAzureCredential` probes many sources, which is slow and can pick the wrong identity silently | A few more lines of code |

## 12. Infrastructure and deployment

**Result.**
- 15 Bicep modules / 65 ARM resources, deployed with `azd`.
- Models: gpt-5.4 and gpt-5.4-mini on GlobalStandard (15,000K TPM quota confirmed in UAE
  North), plus text-embedding-3-large.
- `azd provision --preview` succeeded. The real provision created the resource group, ACR, Log
  Analytics, Key Vault, App Insights, Storage, PostgreSQL, Redis and Search, then failed on the
  alerts (phase 10, fixed).

**Went wrong (hardening findings).**
- The Dockerfile pinned uv 0.5, which can't read the lockfile (revision 3). Its `--frozen` step
  failed and silently fell back to **re-resolving dependencies**, and the final `uv sync` wasn't
  frozen at all. The production image might not have matched the tested lock. Fixed: uv 0.11,
  and `--frozen` on every install.
- The Dockerfile copied a placeholder rules folder. Deleting the placeholder would have broken
  the build, so the `COPY` was removed with it.

**Decision.** Re-provisioning waits until after this evaluation and hardening, as requested.
That keeps the deployment matched to code that has passed every gate.

## 13. Evaluation

**Result.** "All standard methods":
- **IR**: Hit@k, recall@k, precision@k, MRR, MAP@10, nDCG@10.
- **RAGAS-style context metrics**: context recall/precision, answer in context.
- **SQuAD-style answer metrics**: EM, F1, ROUGE-L.
- **Ablations and significance**: 5 retrieval configurations, paired bootstrap p-values.
- **Slices**: question type, difficulty, section, jurisdiction count.
- **Robustness**: typos, case/punctuation, Arabic country names.
- **Safety**: red team plus injections.
- **Calibration**: AUROC and bins.
- **Agent trajectories, judge calibration (Cohen's κ), and regression gates** against
  committed baselines.

**Went wrong, and kept honest.**
- A naive extractive reader scored EM ≈ 0 on positional questions. It was replaced by an
  **oracle** span picker, and the oracle score (EM 0.924, F1 0.966) is reported as a **ceiling,
  not a system score**.
- The Arabic parity gate fired on tiny slices. It now gates only at n ≥ 30 and reports below
  that.
- Retrieval confidence is **not calibrated**: AUROC 0.62, then ≈ 0.5 after the fixes. It is
  reported as a limitation, not hidden, and confidence never gates answers on its own.
- Typos cost 9 points of Hit@1. This is reported as the next retrieval improvement.

| Options | Chosen | Why | Trade-off |
|---|---|---|---|
| Report best-looking numbers / report with CIs, held-out split and limitations | The latter | Numbers in a resume must survive an interviewer's follow-up questions | Less flattering headlines (for example, no answer-accuracy claim yet) |

## 14. Production hardening (this pass)

Brief: clean the repo for production deployment. The pass found **6 defects** that a pure
cleanup would have missed. Each fix was verified.

| # | Finding | Risk if deployed | Fix | Proof |
|---|---|---|---|---|
| 1 | Case graph on in-memory checkpoints while Postgres was billing | Paused reviews lost on restart/scale-out | Keyless Postgres checkpointer, fail-fast | Real-Postgres restart test (CI service added) |
| 2 | Case ownership only in memory | 404 on every resume after a restart | Ownership from the durable checkpoint; queue rebuilt at startup | Same test: tenant isolation and queue after restart |
| 3 | Dockerfile uv 0.5 vs lock revision 3; un-frozen sync | Image not matching the tested dependencies | uv 0.11, `--frozen` everywhere | `uv sync --frozen --dry-run` resolves the lock exactly |
| 4 | Two diverging Arabic normalizers | Routing and search disagree on the same text | One canonical normalizer in the domain layer | Corpus byte-identical (`build_corpus --check`); 274 tests pass |
| 5 | Deleting the placeholder rules folder breaks `COPY` | Image build failure | Removed the `COPY`; documented where the rule pack goes | Dockerfile reviewed; loader accepts a missing folder |
| 6 | Report default pointed at deleted run files | `golden_report` crash | Falls back to the committed evidence run | Ran it |

**Cleanup done.**
- Bytecode and caches removed: 16 `__pycache__` folders.
- The listed eval outputs and `junit.xml` were deleted. The two golden runs that back the
  published numbers were kept as `evals/evidence/`, so every claim stays checkable.
- Placeholders `apps/web/` and `data/sources/guardrails/` removed.
- The root dataset was moved to `evals/datasets/`, and `docs/v1/` to `docs/archive/v1/` with a
  superseded banner.
- `.gitignore` and `.dockerignore` tightened.
- One cross-platform command was added (`scripts/ghidha.py`, with a `Makefile` wrapper).
- CI artifacts now have 14-day retention.

**Deliberately not done**, each with a reason:
- **Module split**: see phase 3.
- **Merging `guards.py` into `guardrails.py`**: they are different layers. `guards` holds pure
  functions (fencing, disposition detection); `guardrails` is the staged pipeline that records
  decisions. Merging would mix them.
- **Corpus to Blob Storage**: 386 KB in git is reviewable and reproducible. Revisit when the
  corpus includes OCR'd primary legal texts.
- **Red-team suite of 100–200 cases and human-labelled judge calibration**: these need domain
  experts and the live models; the harness is ready for both.

## 15. Operations and cost

**Result.**
- Dev runs at roughly **$315–345/month plus tokens** in UAE North, from Azure retail prices via
  the Azure MCP pricing tool.
- The biggest line is APIM Basic v2 at ~$150. Then AI Search Basic ~$74, Redis ~$53, ACR ~$20,
  PostgreSQL ~$15 plus storage, and Container Apps and Log Analytics on usage.
- Budget alerts are in Bicep. Every alert has a runbook.

**Open risk.** The partly provisioned resource group, `rg-ghidha-dev`, is billing now. Either
finish `azd provision` or remove it with `azd down`.

---

## How problems were solved (the method used every time)

1. **Measure before changing**: full run, CIs, slices. A single average hides where it fails.
2. **Localize**: slice by type, section, language and jurisdiction count, then read the worst
   examples by hand.
3. **State a falsifiable hypothesis**, for example "dedup drops the second country".
4. **Make the smallest fix** at the layer that owns the behaviour.
5. **Verify without self-deception**: tune on dev, report held-out, run paired significance
   tests, and check for side effects on other sets (the Arabic seed set improved).
6. **Lock it in**: a regression test, then ratchet the baselines up so CI defends the new level.
7. **Write it down**: the CLAUDE.md lessons log, ADRs, and this file.

## Decision-engineering principles applied

- **Fail closed on safety, fail fast on infrastructure.** The judge never degrades;
  misconfigured Postgres stops startup instead of silently losing data.
- **One owner per concern.** Retries belong to the gateway, tenancy to the harness, and text
  folding to the domain layer.
- **Reversible decisions fast, irreversible ones gated.** Code changes ship behind tests. Azure
  provisioning, deletions and anything billable waited for explicit approval.
- **Defer risky refactors until the safety net is strongest.** The module split waits for live
  evals.
- **Honest metrics over flattering ones.** Every number states its conditions (offline,
  held-out, ceiling).

## Open risks and next steps

| Risk / gap | Impact | Next step |
|---|---|---|
| No live answer-quality numbers | Can't claim answer accuracy | Re-provision, then `golden_eval --live` |
| Long-term memory in process | Approved lessons lost on restart | PostgreSQL table behind the same interface |
| v1 rule pack (85 rules) not in repo | Every answer carries `rule_pack_missing` | Add the JSON rules to `data/sources/guardrails/` and to the image |
| Typos −9 pts Hit@1 | Weaker on messy real queries | Fuzzy matching or query rewrite; re-run the golden set |
| Confidence not calibrated | Can't be used to gate | Calibrate on live judge labels |
| Large graph and API modules | Review friction | Split after live evals (phase 3) |
| Partial deployment billing | Cost without value | Finish provisioning or `azd down` |
