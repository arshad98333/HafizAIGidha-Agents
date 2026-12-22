# ADR 0012 · Per-account token limits, metered at the model

Status: accepted · 2026-12-22

**Context.** Self sign-up lets anyone create an account, and every answer spends Azure OpenAI
tokens. APIM's token limits are keyed on the calling identity, which is the API's managed
identity for every user, so they protect the deployment but cannot tell one person from another.

**Decision.** The API meters tokens per account and enforces a daily and a monthly allowance.

- Each model is wrapped in `MeteredChatModel`, which adds the input and output tokens of every
  call to the account in a context variable set by the request. Answer generation, the judge,
  case drafting and the research agent are all counted without each node knowing about quotas.
- Ask, opening a case and resuming a case check the allowance first; a request already running
  finishes, so an account can go over by at most one request. At the limit the API returns
  `429 token_limit` with the period, the limit and the reset time (UTC day or month).
- Counters live in Redis (`INCRBY` with an expiry per period), shared by all replicas; in memory
  when Redis is not configured. A counter outage fails open and is counted
  (`usage_counter_errors_total`): refusing everyone during a cache blip is worse than a short
  unmetered window.
- Defaults come from settings; admins override per account (null = default, 0 = no model use).
  The overrides live with the roles in the account store.

**Consequences.** Usage is visible to each person and to admins. APIM limits stay as the
deployment-wide backstop. Cached answers cost nothing and count nothing.
