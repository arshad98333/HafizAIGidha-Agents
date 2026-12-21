# ADR 0002 · PostgreSQL for checkpoints, cases and audit

Status: accepted · 2026-12-21

**Decision.** Azure Database for PostgreSQL Flexible Server (Entra auth only), deployed
from Phase 3 (`deployCaseStore`). Phase 1 keeps answers and feedback in an in-memory
`Store` behind the same method names.

**Why.** v1's audit flagged best-effort MongoDB audit writes. Cases, approvals and audit
records are relational and need transactions; `langgraph-checkpoint-postgres` is the most
mature checkpointer; one database simplifies backup and DR (PITR 35 days).
