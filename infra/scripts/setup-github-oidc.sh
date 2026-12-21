#!/usr/bin/env bash
# Keyless CI: GitHub Actions signs in to Azure with OIDC workload identity federation.
# No client secret is created or stored anywhere.
#   ./infra/scripts/setup-github-oidc.sh <github-org>/<repo> <environment: dev|staging|prod> <resource-group>
set -euo pipefail
REPO="$1"; ENVIRONMENT="$2"; RG="$3"
SUB=$(az account show --query id -o tsv)
TENANT=$(az account show --query tenantId -o tsv)
APP_NAME="ghidha-v2-github-${ENVIRONMENT}"

APP_ID=$(az ad app list --display-name "$APP_NAME" --query "[0].appId" -o tsv)
if [ -z "$APP_ID" ]; then
  APP_ID=$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)
  az ad sp create --id "$APP_ID" >/dev/null
fi

# Trust only this repo's GitHub environment (required reviewers apply in prod).
az ad app federated-credential create --id "$APP_ID" --parameters "{
  \"name\": \"github-${ENVIRONMENT}\",
  \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:${REPO}:environment:${ENVIRONMENT}\",
  \"audiences\": [\"api://AzureADTokenExchange\"]
}" >/dev/null || echo "federated credential already exists"

# Least privilege: Contributor + User Access Administrator (for role assignments in Bicep)
# on the subscription because main.bicep creates the resource group and policy definitions.
for ROLE in "Contributor" "User Access Administrator" "Resource Policy Contributor"; do
  az role assignment create --assignee "$APP_ID" --role "$ROLE" --scope "/subscriptions/$SUB" >/dev/null
done

echo "Set these GitHub environment variables (not secrets) for '${ENVIRONMENT}':"
echo "  AZURE_CLIENT_ID=$APP_ID"
echo "  AZURE_TENANT_ID=$TENANT"
echo "  AZURE_SUBSCRIPTION_ID=$SUB"
echo "  AZURE_ENV_NAME=ghidha-${ENVIRONMENT}   (resource group: ${RG})"
