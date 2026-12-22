// Web UI sign-in: the Entra ID app registration (SPA) the browser signs in with, created by
// `azd up` through the Microsoft Graph Bicep extension. No client secret or certificate: a SPA
// uses the authorization code flow with PKCE, and the API only verifies the ID token.
// The deploying identity needs permission to create app registrations in the tenant
// (Application Developer role, or Application.ReadWrite.OwnedBy for a CI identity) and to grant
// delegated consent (DelegatedPermissionGrant.ReadWrite.All) for openid, profile and email.
extension microsoftGraphV1

param token string
@description('Public URL of the app, e.g. https://ca-api-<token>.<domain>. Its /app/auth-redirect.html is registered.')
param appUrl string
@description('Also register the local dev server pages (localhost:8000 and :5173). Off in prod.')
param allowLocalhost bool

var graphAppId = '00000003-0000-0000-c000-000000000000'
var redirectPage = '/app/auth-redirect.html'
var localRedirects = [ 'http://localhost:8000${redirectPage}', 'http://localhost:5173${redirectPage}' ]

resource graph 'Microsoft.Graph/servicePrincipals@v1.0' existing = {
  appId: graphAppId
}

resource web 'Microsoft.Graph/applications@v1.0' = {
  uniqueName: 'ghidha-web-${token}'
  displayName: 'HAFIZAL-GHIDHA web (${token})'
  signInAudience: 'AzureADMyOrg' // single tenant: the API pins this tenant's issuer
  spa: { redirectUris: concat([ '${appUrl}${redirectPage}' ], allowLocalhost ? localRedirects : []) }
  optionalClaims: { idToken: [ { name: 'email', essential: false } ] }
  requiredResourceAccess: [ {
    resourceAppId: graphAppId
    resourceAccess: [
      { id: '37f7f235-527c-4136-accd-4a02d197296e', type: 'Scope' } // openid
      { id: '14dad69e-099b-42c9-810b-d002981feec1', type: 'Scope' } // profile
      { id: '64a6cdd6-aab1-4aaf-94b8-3cc8405e90d0', type: 'Scope' } // email
    ]
  } ]
}

resource webSp 'Microsoft.Graph/servicePrincipals@v1.0' = {
  appId: web.appId
}

// Tenant-wide consent for sign-in scopes only, so users never see a consent prompt.
resource consent 'Microsoft.Graph/oauth2PermissionGrants@v1.0' = {
  clientId: webSp.id
  consentType: 'AllPrincipals'
  resourceId: graph.id
  scope: 'openid profile email'
}

output clientId string = web.appId
output authority string = '${environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0'
