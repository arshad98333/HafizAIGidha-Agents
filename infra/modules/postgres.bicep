// Case store: LangGraph checkpoints, cases, audit log, feedback, eval results (Phase 3).
// Entra ID authentication only; the API identity is the Entra admin.
param location string
param tags object
param token string
param highAvailability bool
param adminPrincipalId string
param adminPrincipalName string

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: 'psql-${token}'
  location: location
  tags: tags
  sku: { name: highAvailability ? 'Standard_D2ds_v5' : 'Standard_B1ms', tier: highAvailability ? 'GeneralPurpose' : 'Burstable' }
  properties: {
    version: '16'
    storage: { storageSizeGB: 32, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: 35, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: highAvailability ? 'ZoneRedundant' : 'Disabled' }
    authConfig: { activeDirectoryAuth: 'Enabled', passwordAuth: 'Disabled', tenantId: tenant().tenantId }
  }
}

resource admin 'Microsoft.DBforPostgreSQL/flexibleServers/administrators@2024-08-01' = {
  parent: pg
  name: adminPrincipalId
  properties: {
    principalType: 'ServicePrincipal'
    principalName: adminPrincipalName
    tenantId: tenant().tenantId
  }
}

resource db 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: 'ghidha'
}

output host string = pg.properties.fullyQualifiedDomainName
