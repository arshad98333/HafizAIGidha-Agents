# ADR 0009 · Keyless Azure: Entra ID tokens for every service, enforced by policy

Status: accepted · 2026-12-21

**Decision.** No API keys, account keys, SAS tokens, shared keys, admin users, passwords or
client secrets exist in code, configuration, pipelines or Key Vault. Every call presents a
Microsoft Entra ID token from a managed identity (Azure), OIDC workload identity (GitHub
Actions) or the developer's `az login` (laptop). `ghidha_adapters/identity.py` is the only
place that chooses the credential; it deliberately does not use `DefaultAzureCredential`, so
an environment-variable client secret can never be picked up.

| Service | Local auth | Caller → identity → role |
|---|---|---|
| Azure OpenAI (AI Services) | `disableLocalAuth: true` | APIM system identity → Cognitive Services OpenAI User |
| API Management (AI gateway) | no subscription keys | API / ingest identity token checked by `validate-azure-ad-token` |
| AI Content Safety | `disableLocalAuth: true` | API identity → Cognitive Services User |
| Azure AI Search | `disableLocalAuth: true` | API → Search Index Data Reader; ingest → Data Contributor + Service Contributor |
| Blob Storage | `allowSharedKeyAccess: false`, OAuth default | API → Storage Blob Data Contributor; ingest → Reader |
| Application Insights | `DisableLocalAuth: true` | API, APIM, ingest → Monitoring Metrics Publisher |
| Container Apps logs | `destination: azure-monitor` (no workspace key) | diagnostic settings |
| Container Registry | admin user off | API identity → AcrPull |
| Key Vault | RBAC mode, purge protection | API → Secrets User (nothing stored today) |
| PostgreSQL (Phase 3) | `passwordAuth: Disabled` | API identity is the Entra admin; token as password |
| Managed Redis (optional) | `accessKeysAuthentication: Disabled` | API identity access policy; token per connection |
| GitHub Actions | no secret | OIDC federated credential (`infra/scripts/setup-github-oidc.sh`) |

**Enforcement.** Custom deny policies (`keyless-policy-definitions.bicep`) assigned only to the
v2 resource group block any resource that re-enables local auth. `tests/adapters/test_keyless.py`
fails the build on key-based code, `listKeys`, shared keys or missing role assignments.

**Known limits.** Redis: tokens are fetched per new connection and pooled connections are
health-checked; for very long-lived connections adopt Microsoft's `redis-entraid` re-auth.
PostgreSQL: the conninfo helper is ready; the pooled checkpointer arrives with Phase 3.
