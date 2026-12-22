<#
.SYNOPSIS
  Register the web UI in an Entra External ID tenant (Google sign-in) and point the app at it.

  Not needed for work accounts in the subscription's own tenant: `azd up` creates that
  registration itself (infra/modules/signin-app.bicep).

.DESCRIPTION
  Creates a single-page-application (SPA) registration with the sign-in redirect pages for local
  development and the deployed Container App, asks for the openid, profile and email permissions
  and the email claim, then stores the client ID and authority in the azd environment and .env.

  External ID tenant (adds Google sign-in): .\infra\scripts\setup-entra-signin.ps1 -TenantId <id> -CiamSubdomain <sub>
  Google itself is then added in the Entra admin center (docs/runbooks/entra-sign-in.md).

  Needs the Azure CLI, signed in as someone who may register applications in that tenant.
#>
param(
  [string]$TenantId = "",
  [string]$CiamSubdomain = "",      # External ID: <sub> of <sub>.ciamlogin.com
  [string]$AppUrl = "",             # deployed API, e.g. https://ca-api-xxxx.uaenorth.azurecontainerapps.io
  [string]$DisplayName = "Hafiz Al-Ghidha web"
)
$ErrorActionPreference = "Stop"

if ($TenantId) { az login --tenant $TenantId --allow-no-subscriptions | Out-Null }
$TenantId = (az account show --query tenantId -o tsv)
if (-not $AppUrl -and (Get-Command azd -ErrorAction SilentlyContinue)) {
  $AppUrl = (azd env get-values 2>$null | Select-String '^GHIDHA_API_URL="?([^"]+)"?' | ForEach-Object { $_.Matches[0].Groups[1].Value })
}

$redirects = @("http://localhost:8000/app/auth-redirect.html", "http://localhost:5173/app/auth-redirect.html")
if ($AppUrl) { $redirects += ($AppUrl.TrimEnd("/") + "/app/auth-redirect.html") }

Write-Host "Registering '$DisplayName' in tenant $TenantId" -ForegroundColor Cyan
$appId = az ad app list --display-name $DisplayName --query "[0].appId" -o tsv
if (-not $appId) { $appId = az ad app create --display-name $DisplayName --sign-in-audience AzureADMyOrg --query appId -o tsv }
$objectId = az ad app show --id $appId --query id -o tsv

# SPA redirect pages, the email claim in ID tokens, and Microsoft Graph openid / profile / email.
$graph = "00000003-0000-0000-c000-000000000000"
$body = @{
  spa = @{ redirectUris = $redirects }
  optionalClaims = @{ idToken = @(@{ name = "email"; essential = $false }) }
  requiredResourceAccess = @(@{
    resourceAppId = $graph
    resourceAccess = @(
      @{ id = "37f7f235-527c-4136-accd-4a02d197296e"; type = "Scope" },  # openid
      @{ id = "14dad69e-099b-42c9-810b-d002981feec1"; type = "Scope" },  # profile
      @{ id = "64a6cdd6-aab1-4aaf-94b8-3cc8405e90d0"; type = "Scope" }   # email
    )
  })
} | ConvertTo-Json -Depth 6 -Compress
$tmp = New-TemporaryFile
[IO.File]::WriteAllText($tmp, $body)  # no byte-order mark (Windows PowerShell 5 adds one with -Encoding utf8)
az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$objectId" --headers "Content-Type=application/json" --body "@$tmp" | Out-Null
Remove-Item $tmp
az ad sp show --id $appId 2>$null | Out-Null; if ($LASTEXITCODE) { az ad sp create --id $appId | Out-Null }
az ad app permission admin-consent --id $appId 2>$null | Out-Null

$authority = if ($CiamSubdomain) { "https://$CiamSubdomain.ciamlogin.com/$TenantId/v2.0" } else { "https://login.microsoftonline.com/$TenantId/v2.0" }

if (Get-Command azd -ErrorAction SilentlyContinue) {
  azd env set GHIDHA_ENTRA_SPA_CLIENT_ID $appId | Out-Null
  azd env set GHIDHA_ENTRA_AUTHORITY $authority | Out-Null
}
$envFile = Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) ".env"
$lines = @(); if (Test-Path $envFile) { $lines = Get-Content $envFile | Where-Object { $_ -notmatch '^GHIDHA_ENTRA_(SPA_CLIENT_ID|AUTHORITY)=' } }
$lines += "GHIDHA_ENTRA_SPA_CLIENT_ID=$appId", "GHIDHA_ENTRA_AUTHORITY=$authority"
[IO.File]::WriteAllLines($envFile, [string[]]$lines)  # UTF-8 without a byte-order mark

Write-Host "`nDone." -ForegroundColor Green
Write-Host "  Client ID : $appId"
Write-Host "  Authority : $authority"
Write-Host "  Redirects : $($redirects -join ', ')"
Write-Host "Saved to the azd environment and .env. Run 'azd up' (or restart run-local.cmd) to use it."
if ($CiamSubdomain) { Write-Host "Next: add Google as an identity provider and a user flow (docs/runbooks/entra-sign-in.md)." }
