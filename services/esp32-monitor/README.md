# ESP32 status feed

## Codex allowance on the M920 CYD

The M920 Services screen shows the remaining five-hour and weekly percentages.
Missing or expired windows show `--`. Every 45 seconds the feed queries the
signed-in Codex Remote CLI through the existing Docker access of the monitor
user. Only allowance fields are returned to the display. The query runs in a
separate thread with a timeout so host metrics continue updating if it fails.
If the live result is unavailable for 90 seconds, the feed falls back to a
recent signed Windows update, then to accessible local session logs.

To enable the Windows source, privately set the GitHub Actions secret
`CYD_KING_USAGE_KEY` to the output of `python scripts/send-king-usage.py --print-key`
on the Windows machine that runs the King sender. This output is a secret. Pipe
it directly into `gh secret set CYD_KING_USAGE_KEY` in the repository, avoiding logs.
The deployment workflow installs it in the private M920 appdata directory.
The first deployment must update the installed deploy helper before it can accept
the key. Run the workflow again after that update.

Run `python scripts/send-king-usage.py --watch` on Windows to relay every 20 seconds.
It uses the existing King DPAPI credential and reads only allowance percentages
from the same session logs. Use the existing Windows task scheduler to keep it
running if desired. The LAN endpoint authenticates updates with HMAC and rejects
timestamps outside 60 seconds. Keep port 8091 private to the LAN. Deploy the feed through Deploy and dispatch ESP32 firmware with target cyd on main. Shared firmware changes require explicit dispatch.

A separate, read-only metrics feed serves the desk display at
`http://192.168.4.27:8091/status`. It runs natively as the existing Docker-enabled
SSH user so `/proc`, thermal sensors and filesystem capacity refer to the host.
It neither requires root nor gives the ESP32 access to the Docker API.
The HTTP handler serves a cached JSON sample; it does not accept commands.
Docker inventory is collected with a bounded `docker ps -a` call every five
seconds. CPU measures interval utilization; memory uses MemAvailable. Media
capacity follows the actual external filesystem at `/srv/homelab/storage`,
not the unrelated `/srv/homelab/media` directory on the root disk.

This deliberately uses a systemd user service rather than Compose to avoid
mounting the host root/proc filesystem and Docker socket into another container.
Source belongs under `/opt/homelab`; no persistent application state is created.
Logs are in the system journal. Beszel and its public authentication are unchanged.

Install source into `/opt/homelab`, then as `sean`:

```bash
bash /opt/homelab/scripts/install-esp32-monitor.sh
# Once, as an administrator, to survive SSH logout and reboot:
sudo loginctl enable-linger sean
```

If the helper reports missing linger, enable it and rerun. The helper is safe
to repeat and restarts the process to load updated source. Normal Compose
deployment does not manage this native service; rerun the helper after updates.

```bash
systemctl --user status esp32-monitor
journalctl --user -u esp32-monitor -n 30
curl --fail http://192.168.4.27:8091/status
```

The endpoint binds only the inventory LAN IPv4, with no Cloudflare route or
router port forwarding. Any client on that LAN can read these basic host metrics;
it is intentionally unauthenticated HTTP. Do not expose port 8091 publicly.
Stale samples (>20 seconds) return 503 instead of old metrics. Unknown paths
return 404. Docker failures return null container metrics, not a healthy count.
Existing port firewalls must allow the ESP32's LAN access to TCP 8091.

For an address change, set `Environment=MONITOR_BIND=<new LAN IP>` in a systemd
user override, update the inventory and firmware URL, then restart/reflash.
To remove: `systemctl --user disable --now esp32-monitor` and remove its user
unit symlink. See [firmware setup](../../hardware/esp32-monitor/README.md).
