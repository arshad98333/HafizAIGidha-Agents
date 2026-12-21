param location string
param tags object
param token string

@secure()
@description('HS256 key for web UI session cookies (Google sign-in).')
param sessionSecret string

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-${token}'
  location: location
  tags: tags
  properties: {
    tenantId: tenant().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enablePurgeProtection: true
    softDeleteRetentionInDays: 90
  }
}

// Read by the API's managed identity (Key Vault Secrets User) through a Container Apps secret
// reference; never written to app settings in clear text.
resource session 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'session-secret'
  properties: { value: sessionSecret, contentType: 'HS256 key' }
}

output name string = kv.name
output sessionSecretUri string = session.properties.secretUri
