# Runbook · Fallback beyond step 2

Step 3 = the other tier answered; step 4 = the alternate provider answered. Both mean the
preferred deployment failed after APIM's retry and region failover.
1. APIM backend pool: is a circuit breaker open? Which backend?
2. Azure OpenAI deployment metrics: 429s (quota) vs 5xx (service).
3. If a retirement or version change is involved, follow the model-change process in the
   build plan (new deployment, full eval in staging, shadow run, gradual switch).
