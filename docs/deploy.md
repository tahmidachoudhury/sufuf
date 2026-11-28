# Deploying the API

**TL;DR:** Merges to `main` that touch `api/` or `deploy/` deploy to the Azure VM automatically. Start and stop the VM from the Actions tab with the `VM power` workflow. The API lives at `https://<API_HOST>` (see the repo variable `API_HOST`).

## Day to day

- Deploy: merge to `main`, or run `Deploy API` from the Actions tab.
- Start or stop the VM: go to Actions, `VM power`, Run workflow, then pick `start`, `stop` or `status`. Stopping deallocates the VM, so it costs almost nothing. Starting redeploys the latest image.
- Check it's up: `curl https://<API_HOST>/healthz` should return `{"status":"ok"}`.

If the VM is stopped when something merges, the deploy pushes the image and warns that it skipped the VM. Start the VM to pick up the image.

## Create the demo masjid

Use the admin key. Ask whoever ran the setup, since it's never in the repo or the logs.

```bash
curl -X PUT https://<API_HOST>/api/v1/masjids/east-london \
  -H "X-API-Key: $SUFUF_ADMIN_KEY" -H "Content-Type: application/json" \
  -d '{"name": "East London Masjid", "capacity": 600}'
```

The engine needs the camera key and `https://<API_HOST>/api/v1` as its API URL.

## One-off setup

Both scripts are safe to re-run.

1. In Azure Cloud Shell (shell.azure.com), or anywhere `az` is signed in, create the resource group, the VM and the Entra app that GitHub signs in as:

   ```bash
   git clone https://github.com/tahmidachoudhury/sufuf && sufuf/infra/azure/azure.sh
   ```

   It prints four values: the client, tenant and subscription IDs and the hostname. None is secret.

2. On a machine with `gh` signed in as a repo admin, pass those values to `github.sh`. It sets the repo variables and generates the API keys as secrets:

   ```bash
   AZURE_CLIENT_ID=... AZURE_TENANT_ID=... AZURE_SUBSCRIPTION_ID=... API_HOST=... infra/azure/github.sh
   ```

   It also saves the keys to `~/.config/sufuf/keys.env` on that machine, readable only by you.

## Run the stack locally

```bash
docker build -f api/Dockerfile -t sufuf-api:local .
cd deploy
printf 'API_IMAGE=sufuf-api:local\nSITE_ADDRESS=:80\nSUFUF_CAMERA_KEY=dev-camera\nSUFUF_ADMIN_KEY=dev-admin\n' > .env
docker compose up -d
curl http://localhost/healthz
```
