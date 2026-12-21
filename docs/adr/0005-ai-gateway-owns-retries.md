# ADR 0005 · APIM AI gateway owns retries and region failover

Status: accepted · 2026-12-21

**Decision.** Every model call goes through API Management (`infra/policies/openai-gateway.xml`):
one retry on 429/5xx, backend pool with circuit breakers that honour `Retry-After`,
per-user TPM and per-tenant monthly token caps, token metrics. The SDK runs with
`max_retries=0`. The application owns tier choice, escalation (fast → strong once), the
alternate provider and degraded mode (`ghidha_agents/fallback.py`).

**Why.** Each failure is retried in exactly one layer, so a regional incident cannot
multiply into a retry storm; v1 retried in the app and ignored `Retry-After`.
