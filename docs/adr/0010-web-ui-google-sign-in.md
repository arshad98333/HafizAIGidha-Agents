# ADR 0010 · Web UI sign-in with Google, roles in the service

Status: superseded by [ADR 0011](0011-web-ui-entra-id-sign-in.md) · 2026-12-22

**Context.** The web UI needs sign-in now, before the Entra app registration and External ID
decision in ADR 0004 are settled. Importers and trainers often have Google accounts, not a
workforce Entra identity.

**Decision.** People sign in to the web UI with Google Identity Services. The API verifies
the Google ID token (Google's signing keys, our client ID as audience, issuer, expiry, verified
email) and issues its own session cookie (HS256, HttpOnly, Secure, SameSite=Lax, 8 hours).
Google says who the user is; the service decides what they may do:

- Roles live in a role store (`config/rbac/accounts.json` in Blob Storage, keyless), not in the
  token, so a change applies on the user's next request. Same roles and permissions as the
  Entra app roles, plus `Admin` (everything + `users:admin`).
- `GHIDHA_ADMIN_EMAILS` lists owners who are always Admin and cannot be demoted or disabled
  from the UI: the service can never lock its owner out.
- A new user has no role (no access) until an Admin grants one, or was invited with roles.
- Cookie requests that change state need the `x-ghidha-csrf` header (a cross-site page cannot
  send it without CORS, which the API does not enable).
- The session key is generated on first start and kept in Blob Storage, read by every replica
  with its managed identity. No secret appears in the infrastructure template (ADR 0009).

Entra bearer tokens keep working unchanged for API clients and service-to-service calls.

**Consequences.** Two identity providers for people until External ID lands; the role model
is shared, so moving the UI to Entra later only replaces the sign-in step. The role store is a
single JSON document (last writer wins across replicas); it moves to PostgreSQL with the case
store in Phase 3.
