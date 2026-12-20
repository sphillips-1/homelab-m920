# Network inventory

Use this document as the reference for homelab LAN addresses. These are documented operational addresses, not secrets or generated application state. Update this inventory when an address changes; do not infer current addresses from older examples elsewhere in the repository.

| Device | Role | LAN IPv4 | Access |
| --- | --- | --- | --- |
| Lenovo ThinkCentre M920Q | Primary homelab server; hostname `homelab` | `192.168.4.27` | SSH: `sean@192.168.4.27` |
| Raspberry Pi Zero 2 | Pi-hole DNS server | `192.168.4.75` | DNS: TCP/UDP 53; admin: `http://192.168.4.75/admin/` |
| ESP32-2432S028 CYD | M920Q status display | `192.168.4.34` (DHCP lease verified by MAC 2026-11-24) | Provisioned devices accept LAN OTA on UDP 3232. |
| Rowanvale | Waveshare King 1.46 Codex display | `192.168.4.21` | MAC `80:45:6b:33:89:94`, UDP 42146 usage, UDP 3232 ArduinoOTA |

## CYD hardware MACs

| Board | Factory MAC | Verification |
| --- | --- | --- |
| Shelf Goblin / M920Q status CYD | `48:9d:31:c0:27:5c` | USB and M920Q LAN neighbor entry, 2026-11-24. |
| M920 Storage (`m920-storage`, formerly Cat) | `68:09:47:85:8e:cc` | M920 USB port 8, 2026-12-20. LAN IPv4 192.168.4.51 verified by MAC on 2026-12-20. |
| M920 Vitals (`m920-vitals`, formerly Ant) | `68:09:47:85:c6:d8` | M920 USB port 7, 2026-12-20. LAN IPv4 192.168.4.49 verified by MAC on 2026-12-20. OTA uses UDP 3232. |

## Kids intranet

- Curiosity Club: `http://192.168.4.27:8092/`, deployed 2026-10-26.
- TCP 8092 binds only to the M920Q LAN address. No Cloudflare route is configured.
- Pi-hole local A record `kids.home.arpa` points to `192.168.4.27` (added 2026-10-26).
  Use `http://kids.home.arpa/`; the LAN proxy shares port 80 with `jellyfin.home.arpa`.
- Offline Vikidia is proxied through the portal; its container has no host port.

## Evidence and maintenance

Addresses recovered on 2026-10-11 from the previous chat **Check Pi-hole health**, with successful checks performed on 2026-10-09:

- M920Q: the user corrected the old `.37` address to `.27`; SSH to `sean@192.168.4.27` returned hostname `homelab`.
- Pi-hole: queries from the laptop and M920Q to `192.168.4.75` succeeded. UDP and TCP DNS worked, blocking was confirmed, and the admin page returned HTTP 200.
- `192.168.4.37` is an outdated M920Q address, not the current reference.

These are historically verified addresses, not a fresh live check on 2026-10-11. Eero DHCP reservations have not been verified. Check or create reservations before depending on these addresses for permanent monitoring.

Pi-hole SSH authentication was unsuccessful during the health check; no working SSH username or credentials are documented here.

## DNS outage monitoring

- Discord server: **Phillips Collab Area**
- Discord channel: **#pihole**
- Notification events: DNS outage after three consecutive failed checks, and recovery.
- Check interval: one minute.
- Discord webhook: configured privately on M920Q; keep the URL outside Git.

The planned Discord outage monitor on the M920Q should query Pi-hole explicitly at `192.168.4.75` and use an independent DNS path for notification delivery. Keep Discord webhook URLs outside Git. Monitoring was deployed on 2026-10-11; see [monitor operations](../services/pihole-monitor/README.md).
