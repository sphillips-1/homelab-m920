# Deployment runbook

Production services deploy through the GitHub Actions **Deploy** workflow on
`main`. Use the [recovery checklist](recovery.md) when rebuilding the existing
installation. Use the [service catalog](../services/README.md) for app-specific
setup and verification.

## Prepare Debian and the runner

1. Install Debian 13 and enable the Intel GPU in firmware. Confirm
   `/dev/dri/renderD*` exists. Use the [network inventory](network-inventory.md)
   for the hostname and LAN address. Keep router port forwarding disabled.
2. From a temporary checkout, run `sudo bash scripts/bootstrap.sh`. Bootstrap
   prepares `/opt/homelab`, Docker, Compose, Tailscale, and host utilities.
   Enroll the machine in the intended tailnet. Use the pipeline for subsequent
   release updates to the canonical checkout.
3. Mount the required disks, verify the sources by UUID, and use
   `sudo bash scripts/create-directories.sh` from `/opt/homelab` if you need
   the directory skeleton before restore. See [storage](storage.md).
4. Register a self-hosted runner labeled `self-hosted`, `linux`, `x64`, and
   `m920`. Install the restricted entry point from `/opt/homelab` with
   `sudo bash scripts/install-container-deployment.sh RUNNER_USER`. See
   [container deployment](container-deployment.md).

## Prepare deployment inputs

- Restore appdata and original secrets before deployment. Create new secrets
  from the service examples only when provisioning new state. Authentik
  requires both `services/authentik/.env` and `.env.invitation`. When deploying
  Readest, prepare its environment before release validation, which runs
  before its normal setup helper. For Cloudflare, restore the protected
  environment, tunnel JSON, and rendered config if restoring ingress.
- Restore the GitHub `infrastructure` environment, HCP Terraform workspace,
  Cloudflare IDs and token, and Authentik URL, token and adoption settings
  as applicable. See [Terraform adoption](terraform-adoption.md).
- Verify the desired mode in `config/cloudflared/desired-mode`, active service
  prerequisites, and optional service inputs. A service can have required
  Compose inputs even when it is conditionally started.

## Deploy and verify

**Merging a PR into main is approval to deploy the reviewed changes.**
Check the exact Actions run and service health before reporting success.
Documentation-only pushes also trigger Deploy.

For Jellyfin, Audiobookshelf and HolyArrs, the owner's merge of an Upstream
apps bot PR is the only approval when the push changes exactly one version
and digest in its expected Compose file and the parent deployed successfully.
Merge one at a time. Wait for Deploy to finish before merging another.
The app job runs the normal host release helper and service checks, then
checks the running container against the pin. It does not provision secrets,
enroll Tailscale or redeploy Folio. A host revision mismatch stops deployment.
Investigate the baseline and use a reviewed manual Deploy for recovery.

Manual runs, mixed changes, missing PR evidence and other updates retain
the infrastructure environment review. Respect that gate. A merge authorizes
the rollout but does not establish that it succeeded. Discord includes the
Actions link on unsuccessful app deployments and omits it on success.
After cleanup, the seven [retired containers](../services/README.md) and old
Readest setup containers should be absent. Readest setup jobs now run with
`--rm`. The stopped `cyd-download` helper can remain. Investigate unexpected
running services by name instead of relying on a fixed container count.


Push reviewed changes to `main` or select **Actions → Deploy → Run workflow →
main**. Deploy runs shared code and container checks and invokes the host
release entry point. That entry point validates Compose, pulls images,
deploys services, reconciles settings, and checks readiness.

Changes under `terraform/` or to `scripts/apply-authentik-blueprint.sh`
trigger **Terraform** separately. Terraform-only pushes skip Deploy.
Mixed pushes start both workflows with independent queues and separate
`infrastructure` approvals. If services require new infrastructure, approve
Terraform first and verify the apply before approving Deploy. For changes
to the Terraform workflow itself, use **Actions → Terraform → Run workflow**
on main to apply explicitly. An unavailable backend does not block Deploy.

Use `scripts/verify-services.sh` for local readiness,
`scripts/verify-jellyfin-gpu.sh` for Quick Sync, and
`scripts/verify-cloudflare-tunnel.sh <safe|sso>` for ingress when configured.
Complete the application checks in the [recovery checklist](recovery.md).
Pair accounts and enter protected credentials using the service guides.

## Recovery automation gaps

The Terraform workflow expects the adoption gate to be set and can
require a reachable Authentik API. Service
reconciliation also assumes existing state in places such as Beszel's owner
account. The torrent and audiobook checks expect specific disk UUIDs, so
substitute disks require reviewed configuration changes. A first-ever
installation with empty appdata has no verified path through these dependencies.
HolyArrs and the Jellyfin video overlay are already in the release path
and require the video storage preflight to pass.

Keep the existing bootstrap and release entry points. Add a read-only recovery
preflight for mounts, permissions, runtime inputs, and external dependencies.
Add a staged Actions workflow that brings up the minimum private stack for
restore or first-time configuration before running the normal production
Terraform and release gates. Add service-aware restore tooling with validated
backups and explicit restore targets, then test the procedure on clean Debian.

## Upstream app updates

Upstream apps runs daily at 10:23 UTC or manually on main. Enable “Allow
GitHub Actions to create and approve pull requests” in Settings → Actions →
General. The workflow only creates PRs. Add DISCORD_APP_UPDATES_WEBHOOK
as a repository Actions secret for new PRs, check failures and Deploy results
on pushes changing tracked image pins. Without the secret notifications skip.

Each matrix job checks the latest stable GitHub release against Compose,
requires a linux/amd64 image and pins its index digest. Review migrations,
plugins, SSO and a restorable backup before merging one update at a time.
Closing a PR skips that version. Close stale PRs when newer releases appear.
A merge to main triggers Deploy. Check the run and actual service version,
especially when video storage is unavailable and HolyArrs can be skipped.
A schema migration may require restoring matching data with the prior image.

To onboard another numeric-tag image, extend the workflow matrix, the map in
scripts/upstream-apps.cjs and the deployment filter in scripts/notify-app-update.cjs.
Run node --test tests/upstream-apps.test.cjs and actionlint before merging.

New Jellyfin, Audiobookshelf and HolyArrs PR alerts link directly to the PR
and exact upstream tag. Discord shows up to 3,500 characters of the upstream
release body when available. Existing PRs are not reannounced.
