// HAFIZAL-GHIDHA v2: Phase 0/1 infrastructure (dev, staging, prod from one template).
// Deployed by `azd up` from GitHub Actions with OIDC. No keys: every service uses Entra ID.
targetScope = 'subscription'

@minLength(1)
@maxLength(20)
@description('azd environment name, e.g. ghidha-dev')
param environmentName string

@description('Primary region. Customer data stays here (UAE North).')
@allowed([ 'uaenorth', 'uaecentral' ])
param location string = 'uaenorth'

@description('Second region for model failover (prompts only). Empty = in-region only, the default until the customer contract allows prompts to leave the UAE.')
param modelFailoverLocation string = ''

@allowed([ 'dev', 'staging', 'prod' ])
param stage string = 'dev'

@description('Model deployments. Exact versions are pinned here and chosen by the Phase 1 eval.')
// Versions from the Foundry catalog (checked 2026-12-21 with Azure MCP). GPT-5.4 models are not
// offered on the regional 'Standard' SKU; 'GlobalStandard' keeps data at rest in UAE North but may
// process prompts in other regions (ADR 0003). The embedding model is regional in UAE North.
param fastModel object = { name: 'gpt-5.4-mini', version: '2026-03-17', capacity: 50, sku: 'GlobalStandard' }
param strongModel object = { name: 'gpt-5.4', version: '2026-03-05', capacity: 30, sku: 'GlobalStandard' }
param embeddingModel object = { name: 'text-embedding-3-large', version: '1', capacity: 50, sku: 'Standard' }

@description('Container image for the API; azd sets this on deploy.')
param apiImage string = 'mcr.microsoft.com/k8se/quickstart:latest'

@description('Deploy the PostgreSQL case store (needed from Phase 3; optional for Phase 1).')
param deployCaseStore bool = false

@description('Enforce keyless with deny policies on the v2 resource group (Audit to only report).')
@allowed([ 'Audit', 'Deny' ])
param keylessPolicyEffect string = 'Deny'

@description('Deploy Azure Managed Redis for the answer cache, session memory and rate limits.')
param deployRedis bool = false

@description('Entra tenant and API audience for token validation in the API.')
param entraTenantId string = tenant().tenantId
param entraApiAudience string = ''

@description('Email for budget and alert notifications.')
param ownerEmail string = ''
@description('Monthly spend cap in the subscription currency; alert at 80%.')
param monthlyBudget int = 500

@description('Principal ID of the deploying user/CI identity, for data-plane roles in dev.')
param principalId string = ''

@description('Create the web UI sign-in app registration in this tenant with the Graph Bicep extension (signin-app.bicep).')
param createSignInApp bool = true

@description('Existing SPA registration of the web UI. When set, it is used instead of creating one (e.g. an External ID tenant for Google; infra/scripts/setup-entra-signin.ps1).')
param entraSpaClientId string = ''

@description('Single-tenant v2.0 authority: https://login.microsoftonline.com/<tenant-id>/v2.0, or https://<sub>.ciamlogin.com/<tenant-id>/v2.0 for External ID (Google federation).')
param entraAuthority string = ''

@description('Comma-separated emails that are always Admin in the web UI.')
param adminEmails string = ''

@description('Roles a self-registered account gets on its first sign-in. Empty = wait for an admin.')
param signupDefaultRoles string = 'Importer'

@description('Default per-account token allowances (admins override per account). Strings: they become env values.')
param tokenLimitDaily string = '250000'
param tokenLimitMonthly string = '5000000'

var token = toLower(uniqueString(subscription().id, environmentName, location))
var tags = { 'azd-env-name': environmentName, app: 'ghidha-v2', stage: stage, 'data-residency': 'uae' }

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${environmentName}'
  location: location
  tags: tags
}

module identity 'modules/identity.bicep' = {
  scope: rg
  name: 'identity'
  params: { location: location, tags: tags, token: token }
}

module monitoring 'modules/monitoring.bicep' = {
  scope: rg
  name: 'monitoring'
  params: { location: location, tags: tags, token: token, ownerEmail: ownerEmail }
}

module ai 'modules/ai.bicep' = {
  scope: rg
  name: 'ai'
  params: {
    location: location
    failoverLocation: modelFailoverLocation
    tags: tags
    token: token
    fastModel: fastModel
    strongModel: strongModel
    embeddingModel: embeddingModel
    logAnalyticsId: monitoring.outputs.logAnalyticsId
  }
}

module search 'modules/search.bicep' = {
  scope: rg
  name: 'search'
  params: { location: location, tags: tags, token: token, sku: stage == 'dev' ? 'basic' : 'standard' }
}

module storage 'modules/storage.bicep' = {
  scope: rg
  name: 'storage'
  params: { location: location, tags: tags, token: token }
}

module gateway 'modules/apim.bicep' = {
  scope: rg
  name: 'apim'
  params: {
    location: location
    tags: tags
    token: token
    publisherEmail: empty(ownerEmail) ? 'noreply@example.com' : ownerEmail
    primaryOpenAiEndpoint: ai.outputs.primaryEndpoint
    failoverOpenAiEndpoint: ai.outputs.failoverEndpoint
    appInsightsId: monitoring.outputs.appInsightsId
    appInsightsConnectionString: monitoring.outputs.appInsightsConnectionString
    apiClientId: identity.outputs.apiClientId
    ingestClientId: identity.outputs.ingestClientId
    skuName: stage == 'dev' ? 'BasicV2' : 'StandardV2'
  }
}

module registry 'modules/registry.bicep' = {
  scope: rg
  name: 'registry'
  params: { location: location, tags: tags, token: token }
}

module keyvault 'modules/keyvault.bicep' = {
  scope: rg
  name: 'keyvault'
  params: { location: location, tags: tags, token: token }
}

module caseStore 'modules/postgres.bicep' = if (deployCaseStore) {
  scope: rg
  name: 'postgres'
  params: {
    location: location
    tags: tags
    token: token
    highAvailability: stage == 'prod'
    adminPrincipalId: identity.outputs.apiPrincipalId
    adminPrincipalName: identity.outputs.apiIdentityName
  }
}

module cache 'modules/redis.bicep' = if (deployRedis) {
  scope: rg
  name: 'redis'
  params: { location: location, tags: tags, token: token, apiPrincipalId: identity.outputs.apiPrincipalId }
}

module api 'modules/containerapps.bicep' = {
  scope: rg
  name: 'containerapps'
  params: {
    location: location
    tags: tags
    token: token
    image: apiImage
    identityId: identity.outputs.apiIdentityId
    identityClientId: identity.outputs.apiClientId
    registryServer: registry.outputs.loginServer
    logAnalyticsId: monitoring.outputs.logAnalyticsId
    minReplicas: stage == 'prod' ? 2 : 0
    createSignInApp: createSignInApp && empty(entraSpaClientId)
    allowLocalhostSignIn: stage != 'prod'
    entraSpaClientId: entraSpaClientId
    entraAuthority: entraAuthority
    env: [
      { name: 'GHIDHA_ENV', value: stage }
      { name: 'GHIDHA_USE_FAKES', value: 'false' }
      { name: 'GHIDHA_APIM_GATEWAY_URL', value: gateway.outputs.openAiGatewayUrl }
      { name: 'GHIDHA_FAST_DEPLOYMENT', value: 'fast' }
      { name: 'GHIDHA_STRONG_DEPLOYMENT', value: 'strong' }
      { name: 'GHIDHA_EMBEDDING_DEPLOYMENT', value: 'embedding' }
      { name: 'GHIDHA_SEARCH_ENDPOINT', value: search.outputs.endpoint }
      { name: 'GHIDHA_SEARCH_INDEX', value: 'legal-corpus' }
      { name: 'GHIDHA_CONTENT_SAFETY_ENDPOINT', value: ai.outputs.primaryEndpoint }
      { name: 'GHIDHA_ENTRA_TENANT_ID', value: entraTenantId }
      { name: 'GHIDHA_ENTRA_API_AUDIENCE', value: entraApiAudience }
      { name: 'GHIDHA_APPLICATIONINSIGHTS_CONNECTION_STRING', value: monitoring.outputs.appInsightsConnectionString }
      { name: 'AZURE_CLIENT_ID', value: identity.outputs.apiClientId }
      { name: 'GHIDHA_REDIS_HOST', value: deployRedis ? cache!.outputs.hostName : '' }
      { name: 'GHIDHA_REDIS_PRINCIPAL_ID', value: identity.outputs.apiPrincipalId }
      { name: 'GHIDHA_STORAGE_ACCOUNT_URL', value: storage.outputs.blobEndpoint }
      { name: 'GHIDHA_POSTGRES_HOST', value: deployCaseStore ? caseStore!.outputs.host : '' }
      { name: 'GHIDHA_POSTGRES_USER', value: identity.outputs.apiIdentityName }
      { name: 'GHIDHA_ALTERNATE_ENABLED', value: 'false' }
      { name: 'GHIDHA_FIRST_TOKEN_TIMEOUT_S', value: '6' }
      { name: 'GHIDHA_ADMIN_EMAILS', value: adminEmails }
      { name: 'GHIDHA_SIGNUP_DEFAULT_ROLES', value: signupDefaultRoles }
      { name: 'GHIDHA_TOKEN_LIMIT_DAILY', value: tokenLimitDaily }
      { name: 'GHIDHA_TOKEN_LIMIT_MONTHLY', value: tokenLimitMonthly }
    ]
  }
}

module keylessDefinitions 'modules/keyless-policy-definitions.bicep' = {
  name: 'keyless-policy-definitions'
}

module keylessAssignment 'modules/keyless-policy-assignment.bicep' = {
  scope: rg
  name: 'keyless-policy-assignment'
  params: { definitionIds: keylessDefinitions.outputs.definitionIds, effect: keylessPolicyEffect }
}

module roles 'modules/roles.bicep' = {
  scope: rg
  name: 'roles'
  params: {
    apiPrincipalId: identity.outputs.apiPrincipalId
    ingestPrincipalId: identity.outputs.ingestPrincipalId
    apimPrincipalId: gateway.outputs.principalId
    deployerPrincipalId: principalId
    searchName: search.outputs.name
    aiAccountName: ai.outputs.primaryName
    failoverAiAccountName: ai.outputs.failoverName
    storageName: storage.outputs.name
    registryName: registry.outputs.name
    keyVaultName: keyvault.outputs.name
    appInsightsName: monitoring.outputs.appInsightsName
  }
}

module budget 'modules/budget.bicep' = if (!empty(ownerEmail)) {
  scope: rg
  name: 'budget'
  params: { amount: monthlyBudget, contactEmail: ownerEmail }
}

output AZURE_LOCATION string = location
output AZURE_RESOURCE_GROUP string = rg.name
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = registry.outputs.loginServer
output GHIDHA_API_URL string = api.outputs.url
output GHIDHA_SIGNIN_CLIENT_ID string = api.outputs.signInClientId
output GHIDHA_SIGNIN_AUTHORITY string = api.outputs.signInAuthority
output GHIDHA_APIM_GATEWAY_URL string = gateway.outputs.openAiGatewayUrl
output GHIDHA_SEARCH_ENDPOINT string = search.outputs.endpoint
output GHIDHA_CONTENT_SAFETY_ENDPOINT string = ai.outputs.primaryEndpoint
output GHIDHA_INGEST_CLIENT_ID string = identity.outputs.ingestClientId
output GHIDHA_STORAGE_ACCOUNT_URL string = storage.outputs.blobEndpoint
output GHIDHA_REDIS_PRINCIPAL_ID string = identity.outputs.apiPrincipalId
