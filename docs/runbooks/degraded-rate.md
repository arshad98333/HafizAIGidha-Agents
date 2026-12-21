# Runbook · Degraded answers > 2%

Degraded = every model tier and the alternate provider failed, or the budget ran out.
1. `ask_completed | summarize count() by fallback_step, tier`.
2. All tiers failing → APIM backend health and circuit-breaker state; Azure status page.
3. Budget-driven → check `route_reasons` and token usage; a prompt or corpus change may
   have grown the context.
