param location string
param tags object
@minLength(13)
param token string

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'cr${token}'
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: { adminUserEnabled: false } // pull with managed identity only (anonymous pull is off by default)
}

output name string = acr.name
output loginServer string = acr.properties.loginServer
