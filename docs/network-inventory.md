# Network inventory

Use this document as the reference for homelab LAN addresses. These are documented operational addresses, not secrets or generated application state. Update this inventory when an address changes; do not infer current addresses from older examples elsewhere in the repository.

| Device | Role | LAN IPv4 | Access |
| --- | --- | --- | --- |
| Lenovo ThinkCentre M920Q | Primary homelab server; hostname `homelab` | `192.168.4.27` | SSH: `sean@192.168.4.27` |
| Pi-hole 2 | Secondary DNS | `192.168.4.44` | TCP/UDP 53, [admin](http://192.168.4.44/admin/), SSH user `sean` |
| Raspberry Pi Zero 2 W | Pi-hole 1, SSH user `admin` | `192.168.4.75` | DNS: TCP/UDP 53; admin: `http://192.168.4.75/admin/` |
| M920 Services | Container health and host uptime | DHCP (`192.168.4.56` verified by MAC 2026-12-22) | Provisioned devices accept LAN OTA on UDP 3232. |
| Rowanvale | Waveshare King 1.46 Codex display | DHCP (observed `192.168.4.34` on 2026-12-21) | MAC `80:45:6b:33:89:94`, UDP 42146 usage, UDP 3232 ArduinoOTA |

Goblin Village pet network identity and deployment are managed by [GoblinPet](https://github.com/sphillips-1/GoblinPet), not by this inventory. The former CYD Cat/Ant boards below are now independent homelab dashboards.

## CYD hardware MACs

| Board | Factory MAC | Verification |
| --- | --- | --- |
| M920 Services (`m920-services`) | `48:9d:31:c0:27:5c` | M920 USB port 5, factory MAC verified 2026-12-22. |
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

Both Pi-holes passed DNS and local record checks. SSH and sudo were verified
on both hosts. Keep local records synchronized and test each resolver directly.
The intended Eero DNS pair is `192.168.4.75` and `192.168.4.44`. Confirm DHCP
reservations and DNS settings in Eero before assuming clients use both.
[PR #31](https://github.com/sphillips-1/homelab-m920/pull/31) tracks automation.
Dedicated deployment keys and Actions credentials were pending at handoff.

## DNS outage monitoring

- Discord server: **Phillips Collab Area**
- Discord channel: **#pihole**
- Notification events: DNS outage after three consecutive failed checks, and recovery.
- Check interval: one minute.
- Discord webhook: configured privately on M920Q; keep the URL outside Git.

The [M920 monitor](../services/pihole-monitor/README.md) checks Pi-hole 1 only.
Delivery uses independent DNS. Check Pi-hole 2 separately.
