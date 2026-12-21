param location string
param tags object
param token string
param image string
param identityId string
param identityClientId string
param registryServer string
param logAnalyticsId string
param minReplicas int
param env array
@description('Container App secrets: Key Vault references resolved with the API identity.')
param secrets array = []

resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-${token}'
  location: location
  tags: tags
  properties: {
    // Keyless: logs flow through Azure Monitor diagnostic settings, not a workspace shared key.
    appLogsConfiguration: { destination: 'azure-monitor' }
    zoneRedundant: false // true with a VNet-integrated environment in Phase 4
  }
}

resource caeDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-log-analytics'
  scope: cae
  properties: {
    workspaceId: logAnalyticsId
    logs: [ { categoryGroup: 'allLogs', enabled: true } ]
    metrics: [ { category: 'AllMetrics', enabled: true } ]
  }
}

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'ca-api-${token}'
  location: location
  tags: union(tags, { 'azd-service-name': 'api' })
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identityId}': {} } }
  properties: {
    managedEnvironmentId: cae.id
    configuration: {
      activeRevisionsMode: 'Multiple' // 0% revision, smoke test, then 10/50/100 traffic shift
      ingress: {
        external: true
        targetPort: 8000
        transport: 'http'
        allowInsecure: false
      }
      registries: [ { server: registryServer, identity: identityId } ]
      secrets: secrets
    }
    template: {
      containers: [ {
        name: 'api'
        image: image
        resources: { cpu: json('1.0'), memory: '2Gi' }
        env: env
        probes: [
          { type: 'Liveness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 10 }
          { type: 'Readiness', httpGet: { path: '/ready', port: 8000 }, periodSeconds: 5 }
        ]
      } ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: 10
        rules: [ { name: 'http', http: { metadata: { concurrentRequests: '20' } } } ]
      }
    }
  }
}

output url string = 'https://${api.properties.configuration.ingress.fqdn}'
output environmentId string = cae.id
output clientId string = identityClientId
