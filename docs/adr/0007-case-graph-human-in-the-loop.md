# ADR 0007 · Case graph: code supervisor, parallel agents, four human checkpoints

Status: accepted · 2026-12-21

**Decision.** The case graph uses LangGraph `Send` for one parser per file, runs the
regulation and evidence-gap agents in parallel, drafts and verifies at most twice, and stops
at `interrupt()` checkpoints H1–H4. The rules engine's assessment is write-once per evidence
hash (`write_once` reducer); new evidence (H2) may produce a new assessment, nothing else
can. The approver's identity is taken from the token, never from the request body. H4 must be
a different person with `case:signoff`.

**Fallbacks.** No drafting model → a code-built memo from the findings. Judge down → the case
goes to H3 flagged, and H4 becomes mandatory.

**Cost.** Checkpoints must be stored in PostgreSQL in production so a case can wait days and
resume on any replica; tests prove resume on a second graph instance sharing a checkpointer.
