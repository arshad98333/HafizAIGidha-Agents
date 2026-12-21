# Runbook · Ask TTFT p95 > 1.5 s

1. App Insights → Logs → `traces | where message == "ask_completed"` → split `customDimensions.ttft_ms` by `tier`,
   `fallback_step`, `language`.
2. If `fallback_step >= 3`: see model-fallback.md.
3. APIM → Metrics → backend latency per backend; check Azure status for Azure OpenAI in
   UAE North.
4. Check `llm-token-limit` 429s (per-user TPM) and deployment capacity (TPM quota).
5. Mitigate: raise deployment capacity, or route more traffic to the fast tier with the
   router feature flag. Record an incident note.
