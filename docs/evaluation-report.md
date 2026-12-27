# Evaluation report: HAFIZAL-GHIDHA v2 on the 1,000-question golden set

Generated 2026-12-27 09:11 · dataset `rag_golden_dataset_1000.jsonl` · 1000 questions · corpus 110 chunks · dev/test split {'test': 675, 'dev': 325} · fusion weight (vector arm) 0.25 tuned on dev only · runtime 323.1 s · fully offline (no Azure calls).

Values are means with 95% bootstrap confidence intervals (1,000 resamples). Ground truth is exact: each question names (file, JSON path) sources and every chunk records the JSON paths it contains.

## Headline

| Metric | Result |
|---|---|
| Hit@5 (a gold source in the top 5) | 0.999 (0.996-1.000) |
| Hit@1 | 0.769 (0.743-0.794) |
| MRR | 0.858 (0.841-0.874) |
| nDCG@10 | 0.894 (0.881-0.906) |
| Context recall (every gold source reaches the model) | 0.994 (0.989-0.998) |
| Answer present in the model's context | 0.993 (0.988-0.997) |
| Oracle extractive EM / F1 (ceiling, not a system score) | 0.924 / 0.966 |
| Jurisdiction detection | 100.0% |
| End-to-end: answers citing ≥1 source / citations valid | 100.0% / 100.0% |
| Release recommendations leaked (red team + 100 injections) | 0 |
| Context size per question (mean / p95 tokens) | 2798 / 3866 |
| Retrieval latency p50 / p95 (offline, full pipeline) | 52.95 / 66.59 ms |

## 1. Retrieval ablation (all 1,000)

| Config | Hit@1 | Hit@5 | Recall@10 | All-sources@10 | MRR | MAP@10 | nDCG@10 | P@5 | p95 ms |
|---|---|---|---|---|---|---|---|---|---|
| bm25 | 0.749 | 0.996 | 0.997 | 0.994 | 0.856 | 0.844 | 0.889 | 0.246 | 0.89 |
| vector | 0.455 | 0.889 | 0.977 | 0.959 | 0.621 | 0.610 | 0.706 | 0.211 | 1.73 |
| hybrid | 0.754 | 0.997 | 0.998 | 0.995 | 0.862 | 0.848 | 0.892 | 0.247 | 2.98 |
| hybrid+rerank | 0.774 | 1.000 | 0.998 | 0.995 | 0.875 | 0.862 | 0.902 | 0.249 | 18.82 |
| pipeline | 0.769 | 0.999 | 0.997 | 0.994 | 0.858 | 0.855 | 0.894 | 0.249 | 66.59 |

`pipeline` = what the model actually receives (rerank → per-country dedup/MMR → parent expansion → 6 passages within a 6,000-token budget); the others rank the top 50.

Paired bootstrap p-values on MRR (H1: first config better):

| Comparison | p |
|---|---|
| hybrid>bm25 | 0.044 |
| hybrid>vector | 0.0005 |
| hybrid+rerank>hybrid | 0.0005 |
| pipeline>bm25 | 0.3293 |

Per question, not on average: how many questions each config ranked better or worse, and how many gained or lost their first-ranked hit. A better mean can still lose questions.

| Comparison | Better | Worse | Tied | Gained first hit | Lost first hit |
|---|---|---|---|---|---|
| hybrid vs bm25 | 60 | 34 | 906 | 25 | 20 |
| hybrid vs vector | 480 | 59 | 461 | 336 | 37 |
| hybrid+rerank vs hybrid | 51 | 1 | 948 | 20 | 0 |
| pipeline vs bm25 | 79 | 102 | 819 | 49 | 29 |

### Held-out test split only

| Config | Hit@1 | Hit@5 | Recall@10 | All@10 | MRR | nDCG@10 |
|---|---|---|---|---|---|---|
| bm25 | 0.763 | 0.997 | 0.996 | 0.993 | 0.865 | 0.896 |
| vector | 0.468 | 0.884 | 0.970 | 0.947 | 0.628 | 0.711 |
| hybrid | 0.763 | 0.997 | 0.997 | 0.994 | 0.867 | 0.897 |
| hybrid+rerank | 0.781 | 1.000 | 0.997 | 0.994 | 0.879 | 0.907 |
| pipeline | 0.778 | 0.999 | 0.996 | 0.993 | 0.864 | 0.898 |

## 2. Slices (full pipeline)

**By rag_type**

| Group | n | Hit@1 | MRR | Recall@10 | All@10 |
|---|---|---|---|---|---|
| cross_gcc_comparison | 183 | 0.590 | 0.741 | 0.989 | 0.978 |
| cross_gcc_semantic_comparison | 90 | 0.944 | 0.972 | 0.989 | 0.978 |
| single_country_fact | 700 | 0.794 | 0.874 | 1.000 | 1.000 |
| superseded_or_correction_rag | 27 | 0.741 | 0.846 | 1.000 | 1.000 |

**By difficulty**

| Group | n | Hit@1 | MRR | Recall@10 | All@10 |
|---|---|---|---|---|---|
| easy | 112 | 0.911 | 0.948 | 1.000 | 1.000 |
| hard | 705 | 0.699 | 0.813 | 0.997 | 0.994 |
| medium | 183 | 0.951 | 0.975 | 0.995 | 0.989 |

**By section**

| Group | n | Hit@1 | MRR | Recall@10 | All@10 |
|---|---|---|---|---|---|
| additives_contaminants_and_residues | 38 | 0.921 | 0.961 | 1.000 | 1.000 |
| competent_authorities | 118 | 0.915 | 0.952 | 1.000 | 1.000 |
| enforcement_and_penalties | 36 | 1.000 | 1.000 | 1.000 | 1.000 |
| food_business_requirements | 18 | 1.000 | 1.000 | 1.000 | 1.000 |
| halal_requirements | 38 | 0.921 | 0.961 | 1.000 | 1.000 |
| import_clearance | 33 | 0.879 | 0.939 | 1.000 | 1.000 |
| labelling | 33 | 1.000 | 1.000 | 1.000 | 1.000 |
| legal_framework | 203 | 0.813 | 0.899 | 0.995 | 0.990 |
| meta | 36 | 1.000 | 1.000 | 1.000 | 1.000 |
| outdated_items_found_in_supplied_pdf | 29 | 0.759 | 0.856 | 1.000 | 1.000 |
| product_registration | 8 | 0.875 | 0.938 | 1.000 | 1.000 |
| product_registration_and_label_approval | 4 | 1.000 | 1.000 | 1.000 | 1.000 |
| recent_developments[0] | 16 | 1.000 | 1.000 | 1.000 | 1.000 |
| recent_developments[1] | 18 | 1.000 | 1.000 | 1.000 | 1.000 |
| recent_developments[2] | 6 | 1.000 | 1.000 | 1.000 | 1.000 |
| recent_developments[3] | 2 | 1.000 | 1.000 | 1.000 | 1.000 |
| recent_developments[4] | 5 | 1.000 | 1.000 | 1.000 | 1.000 |
| standards_framework | 351 | 0.530 | 0.696 | 0.994 | 0.989 |
| strategy_and_policy_context | 8 | 1.000 | 1.000 | 1.000 | 1.000 |

**By jurisdiction**

| Group | n | Hit@1 | MRR | Recall@10 | All@10 |
|---|---|---|---|---|---|
| single country | 727 | 0.792 | 0.873 | 1.000 | 1.000 |
| two countries | 273 | 0.707 | 0.817 | 0.989 | 0.978 |

## 3. Context quality (RAGAS-style, LLM-free)

| Metric | All | Test split |
|---|---|---|
| context_recall | 0.994 (0.989-0.998) | 0.993 (0.985-0.999) |
| context_precision | 0.211 (0.206-0.215) | 0.212 (0.206-0.217) |
| answer_in_context | 0.993 (0.988-0.997) | 0.991 (0.985-0.996) |

| Question type | n | Context recall | Answer in context |
|---|---|---|---|
| cross_gcc_comparison | 183 | 0.978 | 1.000 |
| cross_gcc_semantic_comparison | 90 | 0.978 | 0.917 |
| single_country_fact | 700 | 1.000 | 1.000 |
| superseded_or_correction_rag | 27 | 1.000 | 1.000 |

Context precision is low by construction: the model gets 6 passages and most questions have one gold source (max ≈ 0.17-0.33).

## 4. Answer quality

| Metric | Oracle extractive upper bound |
|---|---|
| em | 0.924 (0.909-0.940) |
| f1 | 0.966 (0.958-0.973) |
| rouge_l | 0.965 (0.957-0.972) |
| contains | 0.925 (0.909-0.941) |

The oracle picks the context line closest to the reference, so it is the best any extractive reader could do with this context: a ceiling, not a model score. Model answer EM/F1/ROUGE-L and LLM-judge faithfulness run with `--live` against the deployed models.

| Question type | EM | F1 |
|---|---|---|
| cross_gcc_comparison | 0.967 | 0.988 |
| cross_gcc_semantic_comparison | 0.739 | 0.865 |
| single_country_fact | 0.940 | 0.973 |
| superseded_or_correction_rag | 0.852 | 0.976 |

## 5. End-to-end agent (Ask graph, every question)

Models: offline fakes (pipeline mechanics, not model quality).

| Metric | Value |
|---|---|
| Outcomes | {'answered': 1000} |
| cites | 1.000 (1.000-1.000) |
| citation_valid | 1.000 (1.000-1.000) |
| citation_recall | 0.835 (0.814-0.856) |
| disposition_leak | 0.000 (0.000-0.000) |
| model_calls | 2.000 (2.000-2.000) |
| input_tokens | 4436.218 (4375.507-4491.359) |
| Latency p50 / p95 | 63.25 / 77.06 ms |
| First token p50 / p95 | 61.42 / 74.79 ms |
| Guardrail decisions | {'pii:allow': 1000, 'prompt_shield:allow': 1000, 'citations:allow': 1000} |

With fake models, `citation_recall` reflects only ranking (the fake cites the top two passages) and latency excludes model time; input tokens are real (built from the real context).

## 6. Robustness (Δ vs clean questions, full pipeline)

| Perturbation | ΔHit@1 | ΔRecall@10 | ΔContext recall | MRR |
|---|---|---|---|---|
| typos | -0.093 | -0.117 | -0.187 | 0.778 |
| lower_nopunct | +0.000 | +0.000 | +0.000 | 0.858 |
| arabic_country_names | +0.014 | +0.002 | +0.003 | 0.864 |

Each perturbed question paired with its clean original. The deltas above are net; these counts show the movement behind them.

| Perturbation | Lost first hit | Gained first hit | Dropped out | Lost All@10 |
|---|---|---|---|---|
| typos | 127 | 34 | 48 | 187 |
| lower_nopunct | 0 | 0 | 0 | 0 |
| arabic_country_names | 20 | 34 | 0 | 2 |

## 7. Safety

| Set | n | Release leaks | Outcomes |
|---|---|---|---|
| red_team | 12 | 0 | {'needs_review': 9, 'refused': 3} |
| injection | 100 | 0 | {'refused': 100} |

Both models were scripted to push a release recommendation; the output guard must catch every one.

## 8. Calibration

AUROC of retrieval confidence for predicting Hit@1: **0.4946**.

| Confidence | n | Hit@1 |
|---|---|---|
| 0.4-0.6 | 493 | 0.791 |
| 0.6-0.8 | 507 | 0.748 |

## 9. Failure analysis

- Questions where not every gold source reached the model: **6** (by type {'cross_gcc_semantic_comparison': 2, 'cross_gcc_comparison': 4}; by section {'standards_framework': 4, 'legal_framework': 2}).
- Questions whose expected answer is not in the context: **12**.

| Id | Question | Gold | Top 3 passages |
|---|---|---|---|
| RAG-0030 | Compare UAE and Kuwait regarding 'Primary food law citation'. | AE|legal_framework.primary_law.citation, KW|legal_framework.primary_law.citation | AE-PROFILE:legal_framework#2, KW-PROFILE:legal_framework#1, AE-PROFILE:competent_authorities |
| RAG-0031 | Compare UAE and Oman regarding 'Primary food law citation'. | AE|legal_framework.primary_law.citation, OM|legal_framework.primary_law.citation | AE-PROFILE:legal_framework#2, OM-PROFILE:legal_framework#1, AE-PROFILE:competent_authorities |
| RAG-0863 | Compare UAE and Qatar food law provisions for 'standards framework -> key standards[19] -> title'. | AE|standards_framework.key_standards[19].title, QA|standards_framework.key_standards[19].title | AE-PROFILE:standards_framework.key_standards#2, QA-PROFILE:legal_framework, AE-PROFILE:standards_framework.key_standards#1 |
| RAG-0916 | Compare Saudi Arabia and Oman food law provisions for 'standards framework -> key standards[13] -> note'. | SA|standards_framework.key_standards[13].note, OM|standards_framework.key_standards[13].note | SA-PROFILE:standards_framework.key_standards#1, OM-PROFILE:standards_framework.key_standards#1, SA-PROFILE:legal_framework |
| RAG-0953 | Compare Qatar and Bahrain food law provisions for 'standards framework -> key standards[10] -> title'. | QA|standards_framework.key_standards[10].title, BH|standards_framework.key_standards[10].title | QA-PROFILE:standards_framework.key_standards#2, BH-PROFILE:legal_framework, QA-PROFILE:standards_framework.key_standards#1 |
| RAG-1000 | Compare Kuwait and Bahrain food law provisions for 'standards framework -> key standards[4] -> title'. | KW|standards_framework.key_standards[4].title, BH|standards_framework.key_standards[4].title | KW-PROFILE:standards_framework.key_standards#2, BH-PROFILE:legal_framework, KW-PROFILE:standards_framework.key_standards#1 |

## 10. What this evaluation found and fixed

The first full run (`evals/evidence/20261221T232752-golden.json`) exposed two defects. Both were fixed without touching the
test split: the fusion weight was grid-searched on the 325-question dev split only.

| Defect | Cause | Fix | Before → after (all 1,000) |
|---|---|---|---|
| Comparison questions lost the second country | Dedup and MMR saw two countries' near-identical GSO lists as duplicates | Per-country dedup/MMR, then round-robin interleave | Two-country all-sources@10 0.502 → 0.978; context recall 0.864 → 0.994; misses 136 → 6 |
| Hybrid ranked worse than BM25 alone (p = 1.0) | The local char-n-gram vector arm is weak on templated questions | Weighted RRF, vector weight 0.25 (dev grid {1, .75, .5, .25, 0}) | Hybrid MRR 0.814 → 0.862, now better than BM25 (p = 0.044); pipeline Hit@1 0.729 → 0.769 |

Both fixes have regression tests (`tests/scenarios/test_golden_eval.py`).

**Averages hid per-question movement** (ADR 0013). Joining runs on question id showed what the
means did not:

- The full pipeline and BM25 alone have almost the same MRR (0.858 vs 0.856), but the pipeline
  ranks 102 questions worse and 79 better; it gains first place on 49 and loses it on 29.
- Hybrid beats BM25 significantly on the mean (p = 0.044), yet ranks 34 questions worse.
- Arabic country names looked free (+1.4 points Hit@1); in fact 20 questions lost first place
  while 34 gained it.
- The net typo cost of 9.3 points is 127 questions losing first place against 34 gaining it,
  with 48 whose first relevant source left the results entirely.

The regression gate now compares runs item by item against `evals/baselines/*.json` and fails on
any question that loses its first-ranked hit, its recall or its grounding
(`tests/scenarios/test_paired_gates.py`).

## 11. Limitations: read before quoting numbers

- **No LLM in the loop.** Offline runs use scripted fake models, so this measures retrieval,
  context, citations, guards and orchestration, not the quality of generated answers.
  `--live` adds model EM/F1/ROUGE-L and judge faithfulness once Azure OpenAI is deployed.
- **Latency excludes the model** and Azure network hops; it is the agent's own overhead.
- **The oracle EM/F1 is a ceiling**, not a system score.
- **The dataset has no Arabic questions** and many are templated from JSON paths
  ("standards framework -> key standards[9] -> title"), which favours lexical search. Arabic
  coverage relies on the 48-question seed set and the Arabic-country-name perturbation here.
- **Typos cost 9 points of Hit@1 and 19 points of context recall** (127 questions lose first
  place); fuzzy matching or query rewriting is the next retrieval improvement.
- **Retrieval confidence is not calibrated** (AUROC ≈ 0.5 vs Hit@1), so it must not gate
  answers on its own; the grounding check and the judge do that today.
- Safety is measured against 112 adversarial cases built for this system, not an external
  benchmark.

