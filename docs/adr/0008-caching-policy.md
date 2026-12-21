# ADR 0008 · Caching: exact on, semantic off

Status: accepted · 2026-12-21

**Decision.** Exact-match answer cache keyed on (normalised question, jurisdictions, tenant,
corpus version, prompt version, rule-pack version); only verified `answered` results are
stored; 24 h TTL; Azure Managed Redis in production. Semantic cache is implemented but off:
near-identical advice questions can need different answers ("chilled" vs "frozen"). If it
is turned on, the threshold stays ≥ 0.97 and the scope includes jurisdiction and corpus.
Follow-up questions in a session bypass the cache.
