# M920Q system map

Repository baseline on 2026-12-20 at `d8d64f67`. This describes documented deployments. Check Actions and service health before reporting live availability.

| Area | Where to start |
| --- | --- |
| Host | Debian 13, Docker, Tailscale and the self-hosted M920 runner. See [host diagnostics](m920-diagnostics.md) and [deployment](deployment-runbook.md). |
| Books | [Booksnatch](../services/folio/README.md) handles requests and imports. Readest and Calibre-Web serve readers. Audiobookshelf serves audio. Identify the responsible importer before using the [metadata approval guide](audiobook-metadata-approval.md). |
| Video | HolyArrs uses a dedicated LAN-only qBittorrent instance. SSD downloads and movie and TV libraries live under /srv/homelab/video-data. [Jellyfin](../services/jellyfin/README.md) uses Intel Quick Sync and private LAN or Tailscale access. |
| Access | Cloudflare DNS and Tunnel, Authentik with Google identity and app-specific authorization. Check [onboarding](user-onboarding.md) for account access and [network inventory](network-inventory.md) for local DNS. Curiosity Club is on the kids intranet. |
| Monitoring | Beszel tracks containers. Pi-hole monitoring covers local DNS. [M920 Vitals and Storage](esp32-deployment.md) show host data. [Rowanvale](../services/codex-remote/README.md) receives Codex allowance updates. |

Check the [service catalog](../services/README.md) for other components. Record a live check with its date, scope and observed result so future sessions can judge its freshness.
