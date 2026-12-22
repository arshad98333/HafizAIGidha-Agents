# Runbook: web UI sign-in with Microsoft Entra ID (and Google)

The web UI signs people in with Microsoft Entra ID. The API checks the ID token (the tenant's
signing keys, the SPA client ID as audience, the tenant's exact issuer, a token issued in the last
10 minutes) and then uses its own role store ([ADR 0011](../adr/0011-web-ui-entra-id-sign-in.md)).

## A. Work accounts (the subscription's tenant): nothing to run

`azd up` creates the registration (`infra/modules/signin-app.bicep`, Microsoft Graph Bicep
extension) and passes its client ID and authority to the app. It is idempotent: later deploys
update the same registration (`uniqueName: ghidha-web-<token>`).

- Redirect pages: `https://<app>/app/auth-redirect.html`, plus `localhost:8000` and `:5173`
  when `stage` is not `prod`.
- No secret or certificate (PKCE). Single tenant. Consent for `openid profile email` only.
- The deploying identity needs to create app registrations and grant delegated consent. A
  person: Application Administrator (or Cloud Application Administrator). A CI identity: Graph
  application permissions `Application.ReadWrite.OwnedBy` and
  `DelegatedPermissionGrant.ReadWrite.All`. Without them, set `GHIDHA_CREATE_SIGNIN_APP=false`
  and supply an existing registration (section B's script works for any tenant).
- Local runs: `run-local.cmd` reads `GHIDHA_SIGNIN_CLIENT_ID` and `GHIDHA_SIGNIN_AUTHORITY`
  from the azd environment, so the local app signs in with the same registration.

## B. Self sign-up (Entra External ID): people create their own account

Only an **external** tenant lets people register. Create one in the Entra admin center
(Manage tenants > Create > External) if you have none, then from the repo root:

```powershell
.\infra\scripts\setup-entra-signin.ps1 -TenantId <external-tenant-id>
azd up
```

The script checks the tenant is External ID, finds its `<sub>.ciamlogin.com` name, registers the
web UI (no secret, consent for `openid profile email`), creates the user flow **"Hafiz Al-Ghidha
sign up and sign in"** (email + password, the email verified with a one-time code, display name
collected) and links the app to it. It then sets `GHIDHA_ENTRA_SPA_CLIENT_ID`,
`GHIDHA_ENTRA_AUTHORITY` and `GHIDHA_CREATE_SIGNIN_APP=false` in the azd environment and `.env`.
If Graph refuses the user-flow step, the script prints the three clicks to do it in the portal.

The sign-in page then shows **Sign in** and **Create account**. A new account gets the roles in
`GHIDHA_SIGNUP_DEFAULT_ROLES` (default `Importer`: ask and open their own cases); set it empty
to make every new account wait for an admin.

**Adding Google** to the same flow: create a Google OAuth client (Web application) with these
redirect URIs, then in the external tenant add Google under External Identities > All identity
providers and tick it in the user flow:

```
https://login.microsoftonline.com/te/<sub>.onmicrosoft.com/oauth2/authresp
https://<tenant-id>.ciamlogin.com/<tenant-id>/federation/oidc/accounts.google.com
https://<tenant-id>.ciamlogin.com/<sub>.onmicrosoft.com/federation/oidc/accounts.google.com
https://<tenant-id>.ciamlogin.com/<tenant-id>/federation/oauth2
https://<tenant-id>.ciamlogin.com/<sub>.onmicrosoft.com/federation/oauth2
```

## Token limits

Every account has a daily and a monthly token allowance (`GHIDHA_TOKEN_LIMIT_DAILY`, default
250,000; `GHIDHA_TOKEN_LIMIT_MONTHLY`, default 5,000,000), counting every model call made for
it. Admins override them per account in **Users and roles > Edit** (empty = default, 0 = no
model use). At the limit, Ask and case actions return `429 token_limit` with the reset time; the
sidebar shows each person their usage. Days and months are UTC.

## Who gets access

Nobody has a role until an admin grants one in **Users and roles**. Emails in
`GHIDHA_ADMIN_EMAILS` are always Admin. Invite someone with roles before their first sign-in to
skip the waiting step.

## When sign-in fails

| Symptom | Cause | Fix |
|---|---|---|
| "Sign-in with Microsoft Entra ID is not configured" | no registration yet | `azd up` (section A) |
| `azd up` fails on `Microsoft.Graph/applications`: insufficient privileges | the deployer cannot register apps | grant the role in section A, or `GHIDHA_CREATE_SIGNIN_APP=false` |
| Entra page: redirect URI mismatch | the page's URL is not registered (a custom domain, or localhost in prod) | add it in `signin-app.bicep` and `azd up` |
| "could not be verified" (401) | token from another tenant or app, or a clock far off | check the authority is the tenant the app is registered in |
| "Entra ID is unreachable" (503) | the API cannot reach the authority | check outbound network from the Container App |
| Signed in, "no role yet" | `GHIDHA_SIGNUP_DEFAULT_ROLES` is empty, or the account is older than the setting | an admin grants a role |
| "You have used your daily token allowance" | the account reached its limit | wait for the reset, or an admin raises the limit |
| Pop-up blocked message | browser blocks the sign-in window | allow pop-ups for the site |
