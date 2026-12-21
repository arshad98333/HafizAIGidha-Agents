param location string
param tags object
param token string
@allowed([ 'basic', 'standard' ])
param sku string

resource search 'Microsoft.Search/searchServices@2024-06-01-preview' = {
  name: 'srch-${token}'
  location: location
  tags: tags
  sku: { name: sku }
  identity: { type: 'SystemAssigned' }
  properties: {
    replicaCount: 1
    partitionCount: 1
    hostingMode: 'default'
    semanticSearch: 'standard'
    disableLocalAuth: true // Entra ID only (Search Index Data Reader/Contributor roles)
    publicNetworkAccess: 'enabled' // private endpoint in Phase 4 hardening
  }
}

output name string = search.name
output endpoint string = 'https://${search.name}.search.windows.net'
