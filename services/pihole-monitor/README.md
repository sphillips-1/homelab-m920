# Pi-hole DNS outage monitoring

The monitor covers Pi-hole 1 only. Check Pi-hole 2 separately using the
[network inventory](../../docs/network-inventory.md).

The M920Q queries Pi-hole 1 (`192.168.4.75`) and Pi-hole 2 (`192.168.4.44`) in separate containers for `example.com` every 60 seconds. Three consecutive failed DNS checks produce one outage message in **Phillips Collab Area / #pihole**. The first successful check after an announced outage produces one recovery message. Successful checks and brief failures are silent. Detection normally takes about two to three minutes plus query timeouts.

The container uses public resolvers `1.1.1.1` and `9.9.9.9` for Discord, independently of the explicit Pi-hole query. No host DNS settings change. This checks DNS resolution availability, not whether filtering is enabled or whether every upstream lookup works; cached answers may still succeed during an upstream outage.

## Storage and credentials

- Source: `/opt/homelab/services/pihole-monitor`.
- Webhook: `/srv/homelab/appdata/monitoring/pihole/discord-webhook.url`, mode `0600`.
- Pi-hole 1 state: `/srv/homelab/appdata/monitoring/pihole/state/state.json`.
- Pi-hole 2 state: `/srv/homelab/appdata/monitoring/pihole2/state/state.json`.
- Both persistent directories are private (`0700`). No credentials or generated state belong in Git.

The process runs as UID/GID 1000 (the verified `sean` account on this M920Q), with all capabilities dropped and a read-only root filesystem. Override `PIHOLE_MONITOR_UID` and `PIHOLE_MONITOR_GID` in an ignored service `.env` if the account changes; the webhook and state must belong to that UID/GID.

Outage state survives container restarts. Failed notifications retry on the next check. Health checks track whether the monitor loop is running; a Pi-hole outage does not mark the monitor itself unhealthy. Notification delivery failures are logged without exposing the webhook.

## Deployment and operations

Enter or rotate the webhook from Windows with `scripts/configure-pihole-discord.ps1`. Deploy through [GitHub Actions](../../docs/container-deployment.md). The pipeline recreates both monitors to pick up replaced bind-mounted files and creates the second state directory with the webhook owner's UID/GID.

```bash
docker logs --tail 20 pihole-monitor
docker exec pihole-monitor python -B /app/monitor.py --check
docker logs --tail 20 pihole2-monitor
docker exec pihole2-monitor python -B /app/monitor.py --check
```

The repository deployment script starts both monitors only when a nonempty webhook exists. Service verification checks both monitor health statuses. Docker's `unless-stopped` policy starts it after reboot unless it was explicitly stopped.

To send clearly labeled outage and recovery tests without disrupting Pi-hole or altering production outage state:

```bash
docker exec pihole-monitor python -B /app/monitor.py --test-notifications
docker exec pihole2-monitor python -B /app/monitor.py --test-notifications
```

Transition tests: `python3 -B tests/test_pihole_monitor.py`. They cover the failure threshold, brief failures, duplicate suppression after restart, recovery, and retry after failed outage/recovery delivery.

To disable monitoring, stop this Compose service; Pi-hole itself is unaffected. This local monitor cannot send alerts when the M920Q, home internet connection, or household power is down. Detecting those requires an independent external heartbeat monitor.

## Initial deployment

On 2026-10-11 the new service files were copied directly from the working repository to `/opt/homelab/services/pihole-monitor` and only this container was started. Live DNS and two labeled Discord notifications succeeded. Existing application containers and Pi-hole were not restarted. The repository deployment hooks manage this service on subsequent main deployments.
