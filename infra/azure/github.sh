#!/usr/bin/env bash
# GitHub side of the one-off setup: repo variables for the workflows, plus fresh API keys as secrets.
# Takes the values azure.sh prints:
#   AZURE_CLIENT_ID=... AZURE_TENANT_ID=... AZURE_SUBSCRIPTION_ID=... API_HOST=... infra/azure/github.sh
# Needs gh signed in as a repo admin, and openssl.
set -euo pipefail

REPO="${REPO:-tahmidachoudhury/sufuf}"
RG="${RG:-rg-sufuf}"
VM="${VM:-vm-sufuf}"
KEYS_FILE="${KEYS_FILE:-$HOME/.config/sufuf/keys.env}"
: "${AZURE_CLIENT_ID:?}" "${AZURE_TENANT_ID:?}" "${AZURE_SUBSCRIPTION_ID:?}" "${API_HOST:?}"

gh variable set AZURE_CLIENT_ID -R "$REPO" -b "$AZURE_CLIENT_ID"
gh variable set AZURE_TENANT_ID -R "$REPO" -b "$AZURE_TENANT_ID"
gh variable set AZURE_SUBSCRIPTION_ID -R "$REPO" -b "$AZURE_SUBSCRIPTION_ID"
gh variable set AZURE_RG -R "$REPO" -b "$RG"
gh variable set AZURE_VM -R "$REPO" -b "$VM"
gh variable set API_HOST -R "$REPO" -b "$API_HOST"

# Fresh API keys, generated once. They go to GitHub secrets and a private local file, never the terminal.
if [ ! -f "$KEYS_FILE" ]; then
  mkdir -p "$(dirname "$KEYS_FILE")"
  umask 077
  printf 'SUFUF_CAMERA_KEY=%s\nSUFUF_ADMIN_KEY=%s\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > "$KEYS_FILE"
fi
# shellcheck disable=SC1090
. "$KEYS_FILE"
gh secret set SUFUF_CAMERA_KEY -R "$REPO" -b "$SUFUF_CAMERA_KEY"
gh secret set SUFUF_ADMIN_KEY -R "$REPO" -b "$SUFUF_ADMIN_KEY"

echo "Done. API will be at https://$API_HOST once the deploy workflow has run. Keys are in $KEYS_FILE."
