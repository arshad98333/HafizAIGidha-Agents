# ADR 0001 · LangGraph with a code supervisor

Status: accepted · 2026-12-21

**Decision.** Both graphs (Ask, Case) are LangGraph `StateGraph`s with deterministic,
code-owned edges. No LLM supervisor, no agent-to-agent messaging.

**Why.** v1's master plan (§5.1) set the principle "rules decide, agents draft, people
approve". LangGraph gives typed state, conditional edges as pure functions, `interrupt()`
for human checkpoints and a Postgres checkpointer for cases that wait days.

**Cost.** A framework dependency whose API moves; pinned in `uv.lock`. Node and state-key
names become a compatibility surface (never renamed in place).
