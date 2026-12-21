// Least privilege: the API reads the index; only the ingestion identity writes it.
param apiPrincipalId string
param ingestPrincipalId string
param apimPrincipalId string
param deployerPrincipalId string
param searchName string
param aiAccountName string
param failoverAiAccountName string
param storageName string
param registryName string
param keyVaultName string
param appInsightsName string

var role = {
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  searchIndexDataContributor: '8ebe5a00-799e-43f5-93ac-243d3dce84a7'
  searchServiceContributor: '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
  cognitiveServicesOpenAIUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  cognitiveServicesUser: 'a97b65f3-24c7-4388-baec-2e87135dc908'
  storageBlobDataContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  storageBlobDataReader: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  keyVaultSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  monitoringMetricsPublisher: '3913510d-42f4-4e42-8a64-420c390055eb'
}

resource search 'Microsoft.Search/searchServices@2024-06-01-preview' existing = { name: searchName }
resource ai 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = { name: aiAccountName }
resource aiFailover 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = if (!empty(failoverAiAccountName)) {
  name: empty(failoverAiAccountName) ? aiAccountName : failoverAiAccountName
}
resource sa 'Microsoft.Storage/storageAccounts@2023-05-01' existing = { name: storageName }
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = { name: registryName }
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' existing = { name: keyVaultName }
resource appi 'Microsoft.Insights/components@2020-02-02' existing = { name: appInsightsName }

// Keyless telemetry: App Insights accepts only Entra-authenticated ingestion.
resource apiTelemetry 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: appi
  name: ra(appi.id, apiPrincipalId, role.monitoringMetricsPublisher)
  properties: { principalId: apiPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.monitoringMetricsPublisher) }
}
resource apimTelemetry 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: appi
  name: ra(appi.id, apimPrincipalId, role.monitoringMetricsPublisher)
  properties: { principalId: apimPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.monitoringMetricsPublisher) }
}
resource ingestTelemetry 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: appi
  name: ra(appi.id, ingestPrincipalId, role.monitoringMetricsPublisher)
  properties: { principalId: ingestPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.monitoringMetricsPublisher) }
}

func ra(scopeId string, principal string, roleId string) string => guid(scopeId, principal, roleId)

// API: read index, Content Safety (Cognitive Services User), pull images, read secrets.
resource apiSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: ra(search.id, apiPrincipalId, role.searchIndexDataReader)
  properties: { principalId: apiPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchIndexDataReader) }
}
resource apiContentSafety 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: ai
  name: ra(ai.id, apiPrincipalId, role.cognitiveServicesUser)
  properties: { principalId: apiPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.cognitiveServicesUser) }
}
resource apiAcr 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: ra(acr.id, apiPrincipalId, role.acrPull)
  properties: { principalId: apiPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.acrPull) }
}
resource apiBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: sa
  name: ra(sa.id, apiPrincipalId, role.storageBlobDataContributor)
  properties: { principalId: apiPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.storageBlobDataContributor) }
}
resource apiKv 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: ra(kv.id, apiPrincipalId, role.keyVaultSecretsUser)
  properties: { principalId: apiPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.keyVaultSecretsUser) }
}

// Ingestion job: write index, manage index/alias definitions, read source documents.
resource ingestSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: ra(search.id, ingestPrincipalId, role.searchIndexDataContributor)
  properties: { principalId: ingestPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchIndexDataContributor) }
}
resource ingestSearchSvc 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: ra(search.id, ingestPrincipalId, role.searchServiceContributor)
  properties: { principalId: ingestPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchServiceContributor) }
}
resource ingestBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: sa
  name: ra(sa.id, ingestPrincipalId, role.storageBlobDataReader)
  properties: { principalId: ingestPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.storageBlobDataReader) }
}

// APIM's identity calls the model backends.
resource apimOpenAi 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: ai
  name: ra(ai.id, apimPrincipalId, role.cognitiveServicesOpenAIUser)
  properties: { principalId: apimPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.cognitiveServicesOpenAIUser) }
}
resource apimOpenAiFailover 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(failoverAiAccountName)) {
  scope: aiFailover
  name: ra(aiFailover.id, apimPrincipalId, role.cognitiveServicesOpenAIUser)
  properties: { principalId: apimPrincipalId, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.cognitiveServicesOpenAIUser) }
}

// Dev only: the deploying engineer can run ingestion and evals from their machine.
resource devSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: search
  name: ra(search.id, deployerPrincipalId, role.searchIndexDataContributor)
  properties: { principalId: deployerPrincipalId, roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchIndexDataContributor) }
}
resource devSearchSvc 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: search
  name: ra(search.id, deployerPrincipalId, role.searchServiceContributor)
  properties: { principalId: deployerPrincipalId, roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.searchServiceContributor) }
}
resource devBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: sa
  name: ra(sa.id, deployerPrincipalId, role.storageBlobDataContributor)
  properties: { principalId: deployerPrincipalId, roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.storageBlobDataContributor) }
}
resource devOpenAi 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: ai
  name: ra(ai.id, deployerPrincipalId, role.cognitiveServicesUser)
  properties: { principalId: deployerPrincipalId, roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', role.cognitiveServicesUser) }
}
