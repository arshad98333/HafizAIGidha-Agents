# Runbook: web UI sign-in with Microsoft Entra ID (and Google)

The web UI signs people in with Microsoft Entra ID. The API checks the ID token (the tenant's
signing keys, the SPA client ID as audience, the tenant's exact issuer, a token issued in the last
10 minutes) and then uses its own role store ([ADR 0011](../adr/0011-web-ui-entra-id-sign-in.md)).

## A. Work accounts only (workforce tenant)

```powershell
az login
.\infra\scripts\setup-entra-signin.ps1          # registers the SPA, sets azd env + .env
azd up
```

## B. Work accounts and Google accounts (Entra External ID)

Google sign-in is offered by an **external** tenant (Entra External ID), not by a workforce tenant.

1. Create or pick the external tenant (Entra admin center, Manage tenants). Note its tenant ID and
   its subdomain (`<sub>` in `<sub>.ciamlogin.com`).
2. Register the web UI there:
   ```powershell
   .\infra\scripts\setup-entra-signin.ps1 -TenantId <external-tenant-id> -CiamSubdomain <sub>
   ```
3. In Google Cloud Console, create an OAuth client (Web application). Add `ciamlogin.com` and
   `microsoftonline.com` as authorised domains on the consent screen, and these redirect URIs:
   ```
   https://login.microsoftonline.com/te/<sub>.onmicrosoft.com/oauth2/authresp
   https://<tenant-id>.ciamlogin.com/<tenant-id>/federation/oidc/accounts.google.com
   https://<tenant-id>.ciamlogin.com/<sub>.onmicrosoft.com/federation/oidc/accounts.google.com
   https://<tenant-id>.ciamlogin.com/<tenant-id>/federation/oauth2
   https://<tenant-id>.ciamlogin.com/<sub>.onmicrosoft.com/federation/oauth2
   ```
4. Entra admin center (external tenant): External Identities, All identity providers, Google:
   paste the Google client ID and secret.
5. User flows: create a sign-up and sign-in flow, tick Google (and Email one-time passcode if you
   want plain email sign-up), collect the Email address attribute, then add the web UI app to it.
6. `azd up` (or restart `run-local.cmd` locally).

Google federation covers Gmail accounts. A Google Workspace domain is federated with SAML instead
(Microsoft's "SAML/WS-Fed identity provider federation" guide).

## Who gets access

Nobody has a role until an admin grants one in **Users and roles**. Emails in
`GHIDHA_ADMIN_EMAILS` are always Admin. Invite someone with roles before their first sign-in to
skip the waiting step.

## When sign-in fails

| Symptom | Cause | Fix |
|---|---|---|
| "Sign-in with Microsoft Entra ID is not configured" | `GHIDHA_ENTRA_SPA_CLIENT_ID` or `GHIDHA_ENTRA_AUTHORITY` empty | run the setup script, then `azd up` |
| Entra page: redirect URI mismatch | the app URL is not registered | rerun the script with `-AppUrl https://<api-url>` |
| "could not be verified" (401) | token from another tenant or app, or a clock far off | check the authority is the tenant the app is registered in |
| "Entra ID is unreachable" (503) | the API cannot reach the authority | check outbound network from the Container App |
| Signed in, "no role yet" | expected for new users | an admin grants a role |
| Pop-up blocked message | browser blocks the sign-in window | allow pop-ups for the site |
