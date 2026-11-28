#!/usr/bin/env bash
# Azure side of the one-off setup. Run it anywhere az is signed in, for example Azure Cloud Shell:
#   git clone https://github.com/tahmidachoudhury/sufuf && sufuf/infra/azure/azure.sh
# Safe to re-run: existing resources are kept.
#
# Creates a resource group with one Ubuntu VM (Docker installed by cloud-init, ports 80 and 443
# open, no SSH from the internet), and an Entra app that GitHub Actions signs in as through OIDC
# with short-lived tokens, scoped to this resource group only. It prints four non-secret values to
# pass to github.sh.
set -euo pipefail

REPO="${REPO:-tahmidachoudhury/sufuf}"
LOCATION="${LOCATION:-uksouth}"
RG="${RG:-rg-sufuf}"
VM="${VM:-vm-sufuf}"
SIZE="${SIZE:-Standard_B2ats_v2}"
DNS_LABEL="${DNS_LABEL:-sufuf-api}"
APP_NAME="${APP_NAME:-github-sufuf-deploy}"
HERE="$(cd "$(dirname "$0")" && pwd)"

SUB_ID=$(az account show --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)
echo "Subscription: $(az account show --query name -o tsv) ($SUB_ID)"

az group create -n "$RG" -l "$LOCATION" -o none

if ! az vm show -g "$RG" -n "$VM" -o none 2>/dev/null; then
  echo "Creating VM $VM ($SIZE)"
  az vm create -g "$RG" -n "$VM" \
    --image Ubuntu2404 --size "$SIZE" \
    --admin-username sufuf --generate-ssh-keys \
    --public-ip-sku Standard --public-ip-address-dns-name "$DNS_LABEL" \
    --nsg-rule NONE \
    --custom-data "$HERE/cloud-init.yaml" -o none
fi
az vm open-port -g "$RG" -n "$VM" --port 80,443 --priority 900 -o none
FQDN=$(az network public-ip show -g "$RG" -n "${VM}PublicIP" --query dnsSettings.fqdn -o tsv)
echo "VM hostname: $FQDN"

APP_ID=$(az ad app list --filter "displayName eq '$APP_NAME'" --query "[0].appId" -o tsv)
if [ -z "$APP_ID" ]; then
  echo "Creating Entra app $APP_NAME"
  APP_ID=$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)
fi
SP_OID=$(az ad sp show --id "$APP_ID" --query id -o tsv 2>/dev/null || az ad sp create --id "$APP_ID" --query id -o tsv)
az ad app federated-credential create --id "$APP_ID" --parameters "{
  \"name\": \"github-main\",
  \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:$REPO:ref:refs/heads/main\",
  \"audiences\": [\"api://AzureADTokenExchange\"]
}" -o none 2>/dev/null || echo "Federated credential already exists"
az role assignment create --assignee-object-id "$SP_OID" --assignee-principal-type ServicePrincipal \
  --role "Virtual Machine Contributor" \
  --scope "/subscriptions/$SUB_ID/resourceGroups/$RG" -o none

echo
echo "Done. Pass these to infra/azure/github.sh:"
echo "  AZURE_CLIENT_ID=$APP_ID AZURE_TENANT_ID=$TENANT_ID AZURE_SUBSCRIPTION_ID=$SUB_ID API_HOST=$FQDN"
