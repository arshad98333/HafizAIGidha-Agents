// Azure AI Services (Azure OpenAI + Content Safety) in the primary region, optionally a
// second account in the failover region with the same deployment names. Local auth off.
param location string
param failoverLocation string
param tags object
param token string
param fastModel object
param strongModel object
param embeddingModel object
param logAnalyticsId string

var deployments = [
  { name: 'fast', model: fastModel }
  { name: 'strong', model: strongModel }
  { name: 'embedding', model: embeddingModel }
]

resource primary 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: 'ais-${token}'
  location: location
  tags: tags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: 'ais-${token}'
    disableLocalAuth: true
    publicNetworkAccess: 'Enabled' // private endpoint in Phase 4 hardening
  }
}

@batchSize(1)
resource primaryDeployments 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = [for d in deployments: {
  parent: primary
  name: d.name
  sku: { name: d.model.sku, capacity: d.model.capacity }
  properties: {
    model: union({ format: 'OpenAI', name: d.model.name }, empty(d.model.version) ? {} : { version: d.model.version })
    versionUpgradeOption: 'NoAutoUpgrade' // a model is never upgraded in place
  }
}]

resource failover 'Microsoft.CognitiveServices/accounts@2024-10-01' = if (!empty(failoverLocation)) {
  name: 'ais-fo-${token}'
  location: empty(failoverLocation) ? location : failoverLocation
  tags: union(tags, { role: 'model-failover-prompts-only' })
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: 'ais-fo-${token}'
    disableLocalAuth: true
    publicNetworkAccess: 'Enabled'
  }
}

@batchSize(1)
resource failoverDeployments 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = [for d in deployments: if (!empty(failoverLocation)) {
  parent: failover
  name: d.name
  sku: { name: d.model.sku, capacity: d.model.capacity }
  properties: {
    model: union({ format: 'OpenAI', name: d.model.name }, empty(d.model.version) ? {} : { version: d.model.version })
    versionUpgradeOption: 'NoAutoUpgrade'
  }
}]

resource diag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-log-analytics'
  scope: primary
  properties: {
    workspaceId: logAnalyticsId
    logs: [ { categoryGroup: 'allLogs', enabled: true } ]
    metrics: [ { category: 'AllMetrics', enabled: true } ]
  }
}

output primaryName string = primary.name
output primaryEndpoint string = primary.properties.endpoint
output failoverName string = empty(failoverLocation) ? '' : failover.name
output failoverEndpoint string = empty(failoverLocation) ? '' : failover!.properties.endpoint
