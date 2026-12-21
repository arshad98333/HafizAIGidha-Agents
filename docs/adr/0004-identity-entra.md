# ADR 0004 · Microsoft Entra ID everywhere

Status: accepted · 2026-12-21

**Decision.** Users sign in with Entra ID (workforce, or External ID for importers — open
question). App roles map to the plan's permissions in `apps/api/ghidha_api/auth.py`.
Workloads use user-assigned managed identities; every Azure resource has local auth
disabled. Replaces v1's dual Auth0 + shared-token setup (v1 finding O5).
