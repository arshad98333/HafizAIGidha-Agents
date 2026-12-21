// Keyless guardrail as code: custom policy definitions (subscription scope; harmless on their
// own). They are ASSIGNED only to the v2 resource group (keyless-policy-assignment.bicep), so
// other workloads in the subscription are never affected.
targetScope = 'subscription'

var rules = [
  {
    name: 'ghidha-keyless-ai-services'
    display: 'Azure AI Services / OpenAI must disable local (key) auth'
    type: 'Microsoft.CognitiveServices/accounts'
    field: 'Microsoft.CognitiveServices/accounts/disableLocalAuth'
    allowed: true
  }
  {
    name: 'ghidha-keyless-search'
    display: 'Azure AI Search must disable API keys'
    type: 'Microsoft.Search/searchServices'
    field: 'Microsoft.Search/searchServices/disableLocalAuth'
    allowed: true
  }
  {
    name: 'ghidha-keyless-storage'
    display: 'Storage accounts must disable shared key access'
    type: 'Microsoft.Storage/storageAccounts'
    field: 'Microsoft.Storage/storageAccounts/allowSharedKeyAccess'
    allowed: false
  }
  {
    name: 'ghidha-keyless-acr'
    display: 'Container registries must disable the admin user'
    type: 'Microsoft.ContainerRegistry/registries'
    field: 'Microsoft.ContainerRegistry/registries/adminUserEnabled'
    allowed: false
  }
  {
    name: 'ghidha-keyless-appinsights'
    display: 'Application Insights must disable local (instrumentation key) auth'
    type: 'Microsoft.Insights/components'
    field: 'Microsoft.Insights/components/DisableLocalAuth'
    allowed: true
  }
]

resource defs 'Microsoft.Authorization/policyDefinitions@2023-04-01' = [for r in rules: {
  name: r.name
  properties: {
    displayName: r.display
    policyType: 'Custom'
    mode: 'Indexed'
    metadata: { category: 'HAFIZAL-GHIDHA keyless' }
    parameters: {
      effect: { type: 'String', allowedValues: [ 'Audit', 'Deny', 'Disabled' ], defaultValue: 'Deny' }
    }
    policyRule: {
      if: {
        allOf: [
          { field: 'type', equals: r.type }
          { field: r.field, notEquals: r.allowed }
        ]
      }
      then: { effect: '[parameters(\'effect\')]' } // Bicep escapes this so the policy (not the template) evaluates it
    }
  }
}]

output definitionIds array = [for (r, i) in rules: defs[i].id]
