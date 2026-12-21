// Azure Managed Redis: exact-answer cache, session memory, per-user rate limits.
// Entra ID auth only (access keys disabled); the API identity gets data access.
param location string
param tags object
param token string
param apiPrincipalId string

resource redis 'Microsoft.Cache/redisEnterprise@2025-04-01' = {
  name: 'amr-${token}'
  location: location
  tags: tags
  sku: { name: 'Balanced_B0' }
  properties: { minimumTlsVersion: '1.2' }
}

resource db 'Microsoft.Cache/redisEnterprise/databases@2025-04-01' = {
  parent: redis
  name: 'default'
  properties: {
    clientProtocol: 'Encrypted'
    port: 10000
    clusteringPolicy: 'OSSCluster'
    evictionPolicy: 'AllKeysLRU'
    accessKeysAuthentication: 'Disabled'
  }
}

resource access 'Microsoft.Cache/redisEnterprise/databases/accessPolicyAssignments@2025-04-01' = {
  parent: db
  name: 'api'
  properties: {
    accessPolicyName: 'default'
    user: { objectId: apiPrincipalId }
  }
}

output hostName string = redis.properties.hostName
