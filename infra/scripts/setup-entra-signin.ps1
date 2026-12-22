<#
.SYNOPSIS
  Turn on self sign-up: register the web UI in an Entra External ID tenant, create the
  "sign up and sign in" user flow, and point the app at it.

  Not needed for work accounts in the subscription's own tenant only: `azd up` creates that
  registration itself (infra/modules/signin-app.bicep), but those users cannot register.

.DESCRIPTION
  In the external tenant this script:
    1. checks it is an External ID tenant and finds its <sub>.ciamlogin.com name;
    2. creates (or updates) a single-page-application registration: sign-in redirect pages for
       local development and the deployed app, openid / profile / email, the email claim, and
       tenant-wide consent so people see no consent prompt;
    3. creates a user flow that lets people sign up with their email and a password (Microsoft
       verifies the email with a one-time code) and links the app to it;
    4. stores the client ID and authority in the azd environment and .env, and stops `azd up`
       from creating the work-account registration (GHIDHA_CREATE_SIGNIN_APP=false).
  Then run `azd up`. Google can be added to the same user flow later (docs/runbooks/entra-sign-in.md).

  Usage: .\infra\scripts\setup-entra-signin.ps1 -TenantId <external-tenant-id>
  Needs the Azure CLI, signed in as an administrator of the external tenant.
#>
param(
  [Parameter(Mandatory = $true)][string]$TenantId,
  [string]$AppUrl = "",             # deployed app; read from the azd environment when empty
  [string]$DisplayName = "Hafiz Al-Ghidha web",
  [string]$FlowName = "Hafiz Al-Ghidha sign up and sign in"
)
$ErrorActionPreference = "Stop"
$graph = "https://graph.microsoft.com/v1.0"

function Invoke-Graph([string]$Method, [string]$Uri, $Body = $null) {
  if ($null -eq $Body) { return (az rest --method $Method --uri $Uri | ConvertFrom-Json) }
  $tmp = New-TemporaryFile
  [IO.File]::WriteAllText($tmp, ($Body | ConvertTo-Json -Depth 12 -Compress))  # no byte-order mark
  try { return (az rest --method $Method --uri $Uri --headers "Content-Type=application/json" --body "@$tmp" | ConvertFrom-Json) }
  finally { Remove-Item $tmp }
}

Write-Host "Signing in to tenant $TenantId" -ForegroundColor Cyan
az login --tenant $TenantId --allow-no-subscriptions | Out-Null
if ($LASTEXITCODE) { throw "az login failed" }

# 1. The tenant must be External ID (CIAM): only those let people create their own accounts.
$org = (Invoke-Graph GET "$graph/organization?`$select=id,displayName,tenantType").value[0]
if ($org.tenantType -ne "CIAM") {
  throw "Tenant '$($org.displayName)' is a $($org.tenantType) tenant. Self sign-up needs an External ID tenant: create one in the Entra admin center (Manage tenants > Create > External)."
}
$initial = (Invoke-Graph GET "$graph/domains").value | Where-Object { $_.isInitial } | Select-Object -First 1
$sub = $initial.id -replace '\.onmicrosoft\.com$', ''
$authority = "https://$sub.ciamlogin.com/$TenantId/v2.0"
Write-Host "External ID tenant '$($org.displayName)' ($sub.ciamlogin.com)" -ForegroundColor Green

# 2. The SPA registration.
if (-not $AppUrl -and (Get-Command azd -ErrorAction SilentlyContinue)) {
  try { $AppUrl = (azd env get-values | Select-String '^GHIDHA_API_URL="?([^"]+)"?' | ForEach-Object { $_.Matches[0].Groups[1].Value }) }
  catch { $AppUrl = "" }  # no azd environment yet: localhost redirect pages only
}
$redirects = @("http://localhost:8000/app/auth-redirect.html", "http://localhost:5173/app/auth-redirect.html")
if ($AppUrl) { $redirects += ($AppUrl.TrimEnd("/") + "/app/auth-redirect.html") }

$graphAppId = "00000003-0000-0000-c000-000000000000"
$app = (Invoke-Graph GET "$graph/applications?`$filter=displayName eq '$DisplayName'").value | Select-Object -First 1
if (-not $app) { $app = Invoke-Graph POST "$graph/applications" @{ displayName = $DisplayName; signInAudience = "AzureADMyOrg" } }
$appId = $app.appId
$objectId = $app.id
Invoke-Graph PATCH "$graph/applications/$objectId" @{
  spa = @{ redirectUris = $redirects }
  optionalClaims = @{ idToken = @(@{ name = "email"; essential = $false }) }
  requiredResourceAccess = @(@{
    resourceAppId = $graphAppId
    resourceAccess = @(
      @{ id = "37f7f235-527c-4136-accd-4a02d197296e"; type = "Scope" },  # openid
      @{ id = "14dad69e-099b-42c9-810b-d002981feec1"; type = "Scope" },  # profile
      @{ id = "64a6cdd6-aab1-4aaf-94b8-3cc8405e90d0"; type = "Scope" }   # email
    )
  })
} | Out-Null
# Look-ups by filter return an empty list rather than an error, which Windows PowerShell 5 would
# turn into a terminating NativeCommandError under ErrorActionPreference=Stop.
$sp = (Invoke-Graph GET "$graph/servicePrincipals?`$filter=appId eq '$appId'").value | Select-Object -First 1
if (-not $sp) { $sp = Invoke-Graph POST "$graph/servicePrincipals" @{ appId = $appId } }
# Tenant-wide consent for the sign-in scopes only, so people see no consent prompt.
$graphSp = (Invoke-Graph GET "$graph/servicePrincipals?`$filter=appId eq '$graphAppId'").value | Select-Object -First 1
$grant = (Invoke-Graph GET "$graph/oauth2PermissionGrants?`$filter=clientId eq '$($sp.id)' and consentType eq 'AllPrincipals'").value |
  Where-Object { $_.resourceId -eq $graphSp.id } | Select-Object -First 1
if (-not $grant) {
  Invoke-Graph POST "$graph/oauth2PermissionGrants" @{
    clientId = $sp.id; consentType = "AllPrincipals"; resourceId = $graphSp.id; scope = "openid profile email"
  } | Out-Null
}
Write-Host "App registration: $appId" -ForegroundColor Green

# 3. The sign-up and sign-in user flow (email + password), linked to the app.
$flowReady = $false
try {
  $flows = (Invoke-Graph GET "$graph/identity/authenticationEventsFlows").value
  $flow = $flows | Where-Object { $_.displayName -eq $FlowName } | Select-Object -First 1
  if (-not $flow) {
    $flow = Invoke-Graph POST "$graph/identity/authenticationEventsFlows" @{
      "@odata.type" = "#microsoft.graph.externalUsersSelfServiceSignUpEventsFlow"
      displayName = $FlowName
      description = "People create their own Hafiz Al-Ghidha account with an email and a password."
      onInteractiveAuthFlowStart = @{
        "@odata.type" = "#microsoft.graph.onInteractiveAuthFlowStartExternalUsersSelfServiceSignUp"
        isSignUpAllowed = $true
      }
      onAuthenticationMethodLoadStart = @{
        "@odata.type" = "#microsoft.graph.onAuthenticationMethodLoadStartExternalUsersSelfServiceSignUp"
        identityProviders = @(@{ id = "EmailPassword-OAUTH" })
      }
      onAttributeCollection = @{
        "@odata.type" = "#microsoft.graph.onAttributeCollectionExternalUsersSelfServiceSignUp"
        attributes = @(
          @{ id = "email"; displayName = "Email Address"; description = "Email address of the user"; userFlowAttributeType = "builtIn"; dataType = "string" },
          @{ id = "displayName"; displayName = "Display Name"; description = "Display Name of the User."; userFlowAttributeType = "builtIn"; dataType = "string" }
        )
        attributeCollectionPage = @{
          views = @(@{
            inputs = @(
              @{ attribute = "email"; label = "Email Address"; inputType = "Text"; hidden = $true; editable = $false; writeToDirectory = $true; required = $true; validationRegEx = '^[^@\s]+@[^@\s]+\.[^@\s]+$' },
              @{ attribute = "displayName"; label = "Display Name"; inputType = "text"; hidden = $false; editable = $true; writeToDirectory = $true; required = $true; validationRegEx = "^.*" }
            )
          })
        }
      }
    }
    Write-Host "Created user flow '$FlowName'" -ForegroundColor Green
  }
  $linked = (Invoke-Graph GET "$graph/identity/authenticationEventsFlows/$($flow.id)/conditions/applications/includeApplications").value
  if (-not ($linked | Where-Object { $_.appId -eq $appId })) {
    Invoke-Graph POST "$graph/identity/authenticationEventsFlows/$($flow.id)/conditions/applications/includeApplications" @{
      "@odata.type" = "#microsoft.graph.authenticationConditionApplication"
      appId = $appId
    } | Out-Null
  }
  $flowReady = $true
  Write-Host "User flow linked to the app" -ForegroundColor Green
} catch {
  Write-Host "`nCould not create the user flow automatically: $($_.Exception.Message)" -ForegroundColor Yellow
  Write-Host "Create it in the Entra admin center (external tenant) instead:" -ForegroundColor Yellow
  Write-Host "  External Identities > User flows > New user flow: name '$FlowName', Email with password,"
  Write-Host "  collect Display Name. Then open it > Applications > Add application > '$DisplayName'."
}

# 4. Point the app at the external tenant.
if (Get-Command azd -ErrorAction SilentlyContinue) {
  azd env set GHIDHA_ENTRA_SPA_CLIENT_ID $appId | Out-Null
  azd env set GHIDHA_ENTRA_AUTHORITY $authority | Out-Null
  azd env set GHIDHA_CREATE_SIGNIN_APP false | Out-Null
}
$envFile = Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) ".env"
$lines = @(); if (Test-Path $envFile) { $lines = Get-Content $envFile | Where-Object { $_ -notmatch '^GHIDHA_ENTRA_(SPA_CLIENT_ID|AUTHORITY)=' } }
$lines += "GHIDHA_ENTRA_SPA_CLIENT_ID=$appId", "GHIDHA_ENTRA_AUTHORITY=$authority"
[IO.File]::WriteAllLines($envFile, [string[]]$lines)  # UTF-8 without a byte-order mark

Write-Host "`nDone." -ForegroundColor Green
Write-Host "  Client ID : $appId"
Write-Host "  Authority : $authority"
Write-Host "  Redirects : $($redirects -join ', ')"
Write-Host "  User flow : $(if ($flowReady) { 'ready' } else { 'create it by hand (above)' })"
Write-Host "Next: 'azd up' for Azure; restart run-local.cmd for local runs."
