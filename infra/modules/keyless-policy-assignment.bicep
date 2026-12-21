// Assign the keyless deny policies to the v2 resource group only.
param definitionIds array
@allowed([ 'Audit', 'Deny' ])
param effect string = 'Deny'

resource assignments 'Microsoft.Authorization/policyAssignments@2024-04-01' = [for (id, i) in definitionIds: {
  name: 'ghidha-keyless-${i}'
  properties: {
    displayName: 'HAFIZAL-GHIDHA keyless ${i}'
    policyDefinitionId: id
    parameters: { effect: { value: effect } }
    enforcementMode: 'Default'
  }
}]
