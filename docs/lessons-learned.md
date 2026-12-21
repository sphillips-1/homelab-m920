# Troubleshooting notes

## A remote session sees old instructions

The [Codex Remote container](../services/codex-remote/README.md) persists its own workspace. A successful production release leaves that clone independent. Check the project directory, branch and upstream before diagnosing a memory problem. Use the [startup steps](context.md) to compare revisions. A feature branch can lack files already on main.

## Jellyfin fails around a reboot

The LAN address may become available after Docker starts. Commit `825c232d` addressed startup ordering. Check address availability and the configured bind address before changing port exposure. For playback problems after startup, check GPU access separately using the [Jellyfin guide](../services/jellyfin/README.md).

## A download appears missing

Identify the queue first. Booksnatch uses folio-qbittorrent, HolyArrs has a video downloader and [M920 qBittorrent](../services/qbittorrent-m920/README.md) has its own configuration. Trace the request through the correct client, mount and importer before retrying. Consult [torrent boot recovery](torrent-boot-recovery.md) for restart issues.

## Rowanvale shows dashes

The reporter sends every 45 seconds. After 90 seconds without data the display shows dashes. Check the last verified receipt and DHCP assignment using the [reporter guide](../services/codex-remote/README.md). Approval notifications were reverted in `d8d64f67`. Missing approval alerts alone say nothing about allowance delivery.
