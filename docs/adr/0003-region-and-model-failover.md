# ADR 0003 · UAE North, in-region by default

Status: proposed — needs the availability check and a customer decision · 2026-12-21

**Decision.** All customer data in UAE North (`location` is restricted to UAE regions in
`infra/main.bicep`). Model deployments use the regional `Standard` SKU. A second region for
model failover is a parameter (`modelFailoverLocation`), empty by default; when set it
receives prompts only, and only if the customer contract allows prompts to leave the UAE.

**Open.** Model, AI Search semantic ranker and Document Intelligence availability in UAE
North could not be checked on 2026-12-21: the only Azure subscription
(`Azure subscription 1`) is disabled. Check in week 1 after it is re-enabled:
`az cognitiveservices model list -l uaenorth -o table`. Record the outcome here.

**Update 2026-12-21 (checked with Azure MCP, subscription now enabled).**
- `gpt-5.4-mini` (2026-03-17) and `gpt-5.4` (2026-03-05) are **not offered on the regional
  `Standard` SKU in any region**. Both are available in UAE North on `GlobalStandard`.
- `text-embedding-3-large` is available on regional `Standard` in UAE North.
- UAE North quota: 15,000K TPM each for gpt-5.4 and gpt-5.4-mini GlobalStandard;
  AI Services, AI Search, Container Apps and API Management have headroom.

Consequence: with GlobalStandard, resources and data at rest stay in UAE North, but prompts
may be **processed** in other Azure regions. That conflicts with the strict reading of the
residency requirement. Options: (a) accept GlobalStandard with customer agreement;
(b) use an older model that has regional Standard in UAE North; (c) wait for regional
availability. The template defaults to (a) for dev; the decision for the pilot is open.
