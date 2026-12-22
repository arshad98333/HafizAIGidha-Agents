param location string
param tags object
param token string
param image string
param identityId string
param identityClientId string
param registryServer string
param logAnalyticsId string
param minReplicas int
param env array
@description('Create the web UI sign-in app registration (signin-app.bicep). Off when an existing one is supplied.')
param createSignInApp bool
@description('Register the localhost sign-in pages too (dev and staging only).')
param allowLocalhostSignIn bool
@description('Existing SPA registration and authority, used when createSignInApp is false (e.g. External ID).')
param entraSpaClientId string
param entraAuthority string

resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-${token}'
  location: location
  tags: tags
  properties: {
    // Keyless: logs flow through Azure Monitor diagnostic settings, not a workspace shared key.
    appLogsConfiguration: { destination: 'azure-monitor' }
    zoneRedundant: false // true with a VNet-integrated environment in Phase 4
  }
}

resource caeDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-log-analytics'
  scope: cae
  properties: {
    workspaceId: logAnalyticsId
    logs: [ { categoryGroup: 'allLogs', enabled: true } ]
    metrics: [ { category: 'AllMetrics', enabled: true } ]
  }
}

var apiName = 'ca-api-${token}'

// The app's public URL is known from the environment's domain before the app exists, so the
// sign-in registration (which needs the URL) can feed its client ID into the app's settings.
module signIn 'signin-app.bicep' = if (createSignInApp) {
  name: 'signin-app'
  params: {
    token: token
    appUrl: 'https://${apiName}.${cae.properties.defaultDomain}'
    allowLocalhost: allowLocalhostSignIn
  }
}

var signInClientId = createSignInApp ? signIn!.outputs.clientId : entraSpaClientId
var signInAuthority = createSignInApp ? signIn!.outputs.authority : entraAuthority

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: apiName
  location: location
  tags: union(tags, { 'azd-service-name': 'api' })
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identityId}': {} } }
  properties: {
    managedEnvironmentId: cae.id
    configuration: {
      // Single: a new revision takes all traffic once its probes pass, and the old one retires.
      // (Multiple with no traffic block pinned traffic to the first, placeholder revision.)
      activeRevisionsMode: 'Single'
      maxInactiveRevisions: 0 // one version only: replaced revisions are deleted, not kept as history
      ingress: {
        external: true
        targetPort: 8000
        transport: 'http'
        allowInsecure: false
      }
      registries: [ { server: registryServer, identity: identityId } ]
    }
    template: {
      containers: [ {
        name: 'api'
        image: image
        resources: { cpu: json('1.0'), memory: '2Gi' }
        env: concat(env, [
          { name: 'GHIDHA_ENTRA_SPA_CLIENT_ID', value: signInClientId }
          { name: 'GHIDHA_ENTRA_AUTHORITY', value: signInAuthority }
        ])
        probes: [
          // Startup can take a while (PostgreSQL pool, corpus load): up to 2 minutes before liveness counts.
          { type: 'Startup', httpGet: { path: '/health', port: 8000 }, periodSeconds: 5, failureThreshold: 24 }
          { type: 'Liveness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 10 }
          { type: 'Readiness', httpGet: { path: '/ready', port: 8000 }, periodSeconds: 5 }
        ]
      } ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: 10
        rules: [ { name: 'http', http: { metadata: { concurrentRequests: '20' } } } ]
      }
    }
  }
}

output url string = 'https://${api.properties.configuration.ingress.fqdn}'
output environmentId string = cae.id
output clientId string = identityClientId
output signInClientId string = signInClientId
output signInAuthority string = signInAuthority
