param location string
param tags object
param token string

resource apiIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-api-${token}'
  location: location
  tags: tags
}

// Separate identity for the ingestion job: it may write the search index, the API may not.
resource ingestIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-ingest-${token}'
  location: location
  tags: tags
}

output apiIdentityId string = apiIdentity.id
output apiIdentityName string = apiIdentity.name
output apiPrincipalId string = apiIdentity.properties.principalId
output apiClientId string = apiIdentity.properties.clientId
output ingestIdentityId string = ingestIdentity.id
output ingestPrincipalId string = ingestIdentity.properties.principalId
output ingestClientId string = ingestIdentity.properties.clientId
