# 0004: Host the API on an Azure VM with Docker Compose

- Status: accepted
- Date: 2026-11-28
- Supersedes: 0003

**TL;DR:** The API runs on one small Azure VM in UK South, in Docker Compose next to Caddy for HTTPS. GitHub Actions deploys every merge to `main`. A manual workflow starts and stops the VM, so it only costs money while we use it.

## Context

ADR 0003 picked the demo laptop plus a Cloudflare tunnel. That ties the demo to one laptop and gives a new address on every tunnel start, so the phone and the status page need reconfiguring each run. We have an Azure subscription to use, and the team wants deploys on merge rather than by hand.

## Options considered

- **Laptop plus tunnel (ADR 0003).** Free and quick, but tied to one machine, and the address changes on every start.
- **Azure Container Apps or App Service.** Managed HTTPS, but SQLite on their file shares is unreliable, and scale to zero brings back the cold start problem.
- **One Azure VM running Docker Compose.** A fixed hostname, a real disk for SQLite, and full control. We manage the box ourselves, but cloud-init and the deploy workflow keep that to almost nothing.

## Decision

- VM: one Ubuntu 24.04 `Standard_B1s` (1 vCPU, 1 GB, in the Azure free tier; the subscription has no quota for the newer B-series v2) in UK South, in the resource group `rg-sufuf`. It has the free Azure hostname `sufuf-api.uksouth.cloudapp.azure.com`. Ports 80 and 443 are open. SSH is closed to the internet. `infra/azure/azure.sh` creates the Azure side. `infra/azure/github.sh` sets the GitHub variables and secrets.
- Stack: `deploy/docker-compose.yml` runs the API image plus Caddy, which gets a Let's Encrypt certificate for the hostname. SQLite stays as chosen in ADR 0002, on a named volume, so the count survives redeploys and restarts. We don't need Redis: the load is a few events a second.
- Deploys: on a merge to `main` that touches `api/` or `deploy/`, the `Deploy API` workflow builds the image and pushes it to GitHub's container registry. It then runs `docker compose up` on the VM through `az vm run-command`. The workflow signs in to Azure with OIDC, so GitHub holds no Azure password. Its role only covers this resource group.
- Power: the `VM power` workflow (start, stop, status) runs from the Actions tab. Stop deallocates the VM, so only the disk is billed. Start redeploys the latest image.
- Keys: the camera and admin keys are GitHub secrets. The deploy writes them to a root-only `.env` on the VM. They never appear in the repo or the workflow logs.

## Consequences

- The phone, the engine and the status page all use one fixed HTTPS address.
- The VM costs about $8 a month if left on, less any free-tier hours, and pennies a day when stopped.
- A merge to `main` while the VM is stopped pushes the image but doesn't deploy it. The next start picks it up.
- Deploys through `run-command` take about a minute, slower than SSH, but there's no open SSH port or key to manage.
- One VM is a single point of failure. That is fine for the demo, and we would revisit it for a real pilot.
