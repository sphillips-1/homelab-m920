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

For **Deploy** and **Deploy Codex Remote**, the repository owner's merge
of a same-repository PR into main is the production approval. GitHub must
associate the exact push with one merged PR. Its first parent must match
the previous main SHA and have a successful Deploy run. Merge one at a time
and wait for completion. The main host release checks the actual checkout
against that baseline and stops on mismatch. Review drift before running
a manual Deploy.

The general route uses the m920-merged environment without infrastructure
secrets. It preserves the running Folio Hardcover token and the existing
Codex Remote signing key. Use protected manual runs to bootstrap or rotate
those credentials. The isolated Jellyfin, Audiobookshelf and HolyArrs bot
image route uses the same host helper and verifies the running pin without
reprovisioning Folio or Tailscale.

Direct pushes, manual runs, ambiguous merges, missing or unsuccessful
parent deployments and mixed Terraform changes retain infrastructure review.
Terraform, device updates, diagnostics and storage maintenance retain their
own controls. Discord links to unsuccessful app deployments only.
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
