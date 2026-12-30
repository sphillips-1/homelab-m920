# Operating decisions

| Decision | Reason and consequence |
| --- | --- |
| Manage production through GitHub Actions | Desktop and remote work share a reviewable release history. Follow the [deployment runbook](deployment-runbook.md) and use the relevant workflow for rollback. Never deploy over SSH. |
| Separate infrastructure and data | A clean checkout can replace /opt/homelab. Rebuilding it cannot restore databases or books. Consult [storage](storage.md) and [recovery](recovery.md) before moving paths or changing mounts. |
| Choose access per service | Keep router forwarding disabled. Public apps use the documented [tunnel](cloudflare-tunnel.md) and [application access controls](application-sso.md). Preserve private access for Jellyfin and local downloaders when changing routes. |
| Keep Codex Remote isolated | Its persistent /workspace clone lets development proceed without mounting the production checkout, media or Docker socket. [Remote setup](../services/codex-remote/README.md) describes the separate workflow and pairing process. |
| Give Booksnatch its own downloader | Its private network and separate application state keep book requests independent of the video queue. Preserve the internal Folio names in paths and access groups during branding changes. See [Booksnatch](../services/folio/README.md). |

For a new decision, record the constraint, chosen approach, tradeoff and supporting issue or commit. Include discarded alternatives only when there is evidence for them.

## Review upstream image upgrades individually

Use one PR per app release because schema migrations can prevent image-only
rollback. Keep production changes in the existing main deployment pipeline.

## Approval by merge

An owner merge authorizes M920 service deployments when the parent revision
deployed successfully. Use a separate environment for merged releases so
the shared infrastructure reviewer and secrets stay protected for Terraform,
manual provisioning and recovery. See the [runbook](deployment-runbook.md).
