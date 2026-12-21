param location string
param tags object
param token string
param ownerEmail string

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${token}'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 90 // prompts/answers are logged only redacted and sampled; 90-day default
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${token}'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
    DisableLocalAuth: true // keyless: only Entra ID tokens can ingest (Monitoring Metrics Publisher)
  }
}

resource actionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = if (!empty(ownerEmail)) {
  name: 'ag-oncall-${token}'
  location: 'global'
  tags: tags
  properties: {
    groupShortName: 'ghidha'
    enabled: true
    emailReceivers: [ { name: 'owner', emailAddress: ownerEmail, useCommonAlertSchema: true } ]
  }
}

// Alerts from the build plan. The API logs one `ask_completed` record per request.
// Scoped to the App Insights resource, so queries use its classic schema
// (`traces`, `customDimensions`), not the workspace tables (`AppTraces`).
var alerts = [
  {
    name: 'ttft-p95'
    description: 'Ask first token p95 above 1.5 s for 15 min (runbook: docs/runbooks/ttft-p95.md)'
    query: 'traces | where message == "ask_completed" | summarize p95 = percentile(todouble(customDimensions.ttft_ms), 95) | where p95 > 1500'
    severity: 2
  }
  {
    name: 'semantic-failure-rate'
    description: 'Failed answers above 1% for 15 min (runbook: docs/runbooks/semantic-failure-rate.md)'
    query: 'traces | where message == "ask_completed" | summarize total = count(), failed = countif(tostring(customDimensions.outcome) == "failed") | where total > 20 and todouble(failed) / total > 0.01'
    severity: 1
  }
  {
    name: 'degraded-rate'
    description: 'Degraded answers above 2% for 15 min (runbook: docs/runbooks/degraded-rate.md)'
    query: 'traces | where message == "ask_completed" | summarize total = count(), degraded = countif(tostring(customDimensions.outcome) == "degraded") | where total > 20 and todouble(degraded) / total > 0.02'
    severity: 2
  }
  {
    name: 'fallback-beyond-step-2'
    description: 'Any tier or provider fallback (runbook: docs/runbooks/model-fallback.md)'
    query: 'traces | where message == "ask_completed" | where toint(customDimensions.fallback_step) >= 3'
    severity: 3
  }
]

resource rules 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = [for a in alerts: if (!empty(ownerEmail)) {
  name: 'alert-${a.name}-${token}'
  location: location
  tags: tags
  properties: {
    description: a.description
    severity: a.severity
    enabled: true
    scopes: [ appInsights.id ]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      allOf: [ {
        query: a.query
        timeAggregation: 'Count'
        operator: 'GreaterThan'
        threshold: 0
        failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
      } ]
    }
    actions: { actionGroups: [ actionGroup.id ] }
  }
}]

output logAnalyticsId string = logs.id
output appInsightsId string = appInsights.id
output appInsightsName string = appInsights.name
output appInsightsConnectionString string = appInsights.properties.ConnectionString
