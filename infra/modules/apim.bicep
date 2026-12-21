// API Management AI gateway in front of Azure OpenAI. Backend pool across the primary and
// (optional) failover region with circuit breakers. Policy: ../policies/openai-gateway.xml
param location string
param tags object
param token string
param publisherEmail string
param primaryOpenAiEndpoint string
param failoverOpenAiEndpoint string
param appInsightsId string
@secure()
param appInsightsConnectionString string
param apiClientId string
param ingestClientId string
param tokensPerMinutePerUser int = 20000
param monthlyTokenQuotaPerTenant int = 50000000
@allowed([ 'BasicV2', 'StandardV2' ])
param skuName string = 'StandardV2'

resource apim 'Microsoft.ApiManagement/service@2024-05-01' = {
  name: 'apim-${token}'
  location: location
  tags: tags
  sku: { name: skuName, capacity: 1 }
  identity: { type: 'SystemAssigned' }
  properties: {
    publisherEmail: publisherEmail
    publisherName: 'HAFIZAL-GHIDHA'
  }
}

var breaker = {
  rules: [ {
    name: 'trip-on-429-5xx'
    failureCondition: {
      count: 3
      interval: 'PT1M'
      statusCodeRanges: [ { min: 429, max: 429 }, { min: 500, max: 599 } ]
    }
    tripDuration: 'PT1M'
    acceptRetryAfter: true
  } ]
}

resource primaryBackend 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  parent: apim
  name: 'openai-primary'
  properties: {
    url: '${primaryOpenAiEndpoint}openai'
    protocol: 'http'
    circuitBreaker: breaker
  }
}

resource failoverBackend 'Microsoft.ApiManagement/service/backends@2024-05-01' = if (!empty(failoverOpenAiEndpoint)) {
  parent: apim
  name: 'openai-failover'
  properties: {
    url: '${failoverOpenAiEndpoint}openai'
    protocol: 'http'
    circuitBreaker: breaker
  }
}

resource pool 'Microsoft.ApiManagement/service/backends@2024-05-01' = {
  parent: apim
  name: 'openai-pool'
  properties: {
    type: 'Pool'
    pool: {
      services: concat(
        [ { id: primaryBackend.id, priority: 1, weight: 1 } ],
        empty(failoverOpenAiEndpoint) ? [] : [ { id: failoverBackend.id, priority: 2, weight: 1 } ]
      )
    }
  }
}

var namedValues = {
  'entra-tenant-id': tenant().tenantId
  'api-client-id': apiClientId
  'ingest-client-id': ingestClientId
  'tokens-per-minute-per-user': string(tokensPerMinutePerUser)
  'monthly-token-quota-per-tenant': string(monthlyTokenQuotaPerTenant)
}

resource nv 'Microsoft.ApiManagement/service/namedValues@2024-05-01' = [for item in items(namedValues): {
  parent: apim
  name: item.key
  properties: { displayName: item.key, value: item.value }
}]

resource logger 'Microsoft.ApiManagement/service/loggers@2024-05-01' = {
  parent: apim
  name: 'appinsights'
  properties: {
    loggerType: 'applicationInsights'
    resourceId: appInsightsId
    // Keyless ingestion: App Insights has local auth disabled; APIM's identity authorises writes.
    credentials: { connectionString: appInsightsConnectionString, identityClientId: 'SystemAssigned' }
  }
}

resource openaiApi 'Microsoft.ApiManagement/service/apis@2024-05-01' = {
  parent: apim
  name: 'openai-gw'
  properties: {
    displayName: 'Azure OpenAI gateway'
    path: 'openai-gw/openai'
    protocols: [ 'https' ]
    subscriptionRequired: false // callers authenticate with Entra tokens (validated in policy)
    serviceUrl: '${primaryOpenAiEndpoint}openai'
    // No spec import: an external OpenAPI link can move (it did: 404) and fail the whole
    // deployment. The gateway is a pass-through; the policy routes, limits and authenticates.
  }
}

// Pass-through operations: every Azure OpenAI path (chat/completions, embeddings, responses).
var passthroughMethods = [ 'POST', 'GET' ]
resource passthroughOps 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = [for m in passthroughMethods: {
  parent: openaiApi
  name: 'passthrough-${toLower(m)}'
  properties: {
    displayName: '${m} /*'
    method: m
    urlTemplate: '/*'
  }
}]

resource apiPolicy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = {
  parent: openaiApi
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: loadTextContent('../policies/openai-gateway.xml')
  }
  dependsOn: [ nv, pool ]
}

resource diagnostics 'Microsoft.ApiManagement/service/apis/diagnostics@2024-05-01' = {
  parent: openaiApi
  name: 'applicationinsights'
  properties: {
    loggerId: logger.id
    alwaysLog: 'allErrors'
    sampling: { samplingType: 'fixed', percentage: 100 }
    // Prompts and answers are not logged at the gateway (residency + PII).
    frontend: { request: { body: { bytes: 0 } }, response: { body: { bytes: 0 } } }
    backend: { request: { body: { bytes: 0 } }, response: { body: { bytes: 0 } } }
  }
}

output principalId string = apim.identity.principalId
output openAiGatewayUrl string = '${apim.properties.gatewayUrl}/openai-gw'
