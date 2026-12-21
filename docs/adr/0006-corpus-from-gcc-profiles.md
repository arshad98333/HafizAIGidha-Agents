# ADR 0006 · First corpus: the six GCC country profiles

Status: accepted for Phase 1; superseded in Phase 2 by primary legal texts · 2026-12-21

**Decision.** Corpus 2026.12.21 is built from v1's `gcc_food_law_json/` (schema 1.0.0,
compiled 2026-07-28): 110 chunks, one per profile section, split by sub-key above ~700
tokens. Citation key `{ISO2}-PROFILE:{section}[.{subkey}|#{n}]`. `official_sources` is kept
as chunk metadata, not as a passage.

**Limits.** The profiles are English summaries with Arabic names, not the Arabic primary
texts the plan targets. Four of six were reconstructed from secondary sources (see
`data/sources/gcc_food_law_json/CHANGELOG_AND_VERIFICATION.md`); Bahrain is
medium-high confidence. Grouped keys (`#n`) are positional and can shift when a profile
changes; the corpus version pins them.

**Retrieval baseline (local BM25 + glossary, 48-question seed set).** recall@10 1.00,
recall@3 0.94, MRR 0.81; Arabic MRR 0.77 vs English 0.77. Recall@10 is easy here (≈20
chunks per country after the jurisdiction filter); judge on recall@3 and MRR. The plan's
0.90 / 0.85 gate applies to the Azure hybrid configuration and a 300-question set.
