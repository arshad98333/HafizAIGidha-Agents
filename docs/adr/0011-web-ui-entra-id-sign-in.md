# ADR 0011 · Web UI sign-in with Microsoft Entra ID, Google through External ID

Status: accepted · 2026-12-22 · supersedes ADR 0010

**Context.** ADR 0010 signed people in with Google directly, next to Entra ID for API clients:
two identity providers to secure and audit. The owners want one: Entra ID, with Google accounts
still able to sign in.

**Decision.** The web UI signs in with Microsoft Entra ID through MSAL (popup, single-page app
registration, `openid profile email`). Google accounts sign in through **Entra External ID**
federation, so the app sees one issuer whichever account people use. The API:

- verifies the ID token against the configured single-tenant authority: its published keys, the
  SPA client ID as audience, its exact issuer (never `common` or `organizations`), expiry, and an
  issue time within 10 minutes (the token is exchanged once, right after sign-in);
- takes the email from `email` (External ID: verified by an email code or by Google) or from
  `preferred_username` (workforce tenants);
- issues its own session cookie and keeps roles in its role store (unchanged from ADR 0010:
  admins grant roles in the UI; `GHIDHA_ADMIN_EMAILS` are always Admin).

The registration is infrastructure as code: `infra/modules/signin-app.bicep` (Microsoft Graph Bicep
extension, pinned in `infra/bicepconfig.json`) creates it during `azd up`, with the app URL taken
from the Container Apps environment's domain so no second deploy is needed. It has no client
secret or certificate (PKCE), is single tenant, registers localhost pages only outside prod, and
grants tenant-wide consent for `openid profile email` only. A registration in another tenant
(External ID for Google) is supplied with `GHIDHA_ENTRA_SPA_CLIENT_ID` instead.

Entra bearer tokens with app roles keep working for API clients (ADR 0004).

**Consequences.** One identity provider for people and services. Google needs an external tenant
and a one-time federation set-up (docs/runbooks/entra-sign-in.md); Google Workspace domains use
SAML federation. Because only one tenant's issuer is accepted, a user of another tenant cannot
claim an admin's email.
