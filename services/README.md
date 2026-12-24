# Services

Service directories hold rebuildable configuration and application setup notes.
Keep persistent state under `/srv/homelab/appdata` and media under the paths in
the [storage guide](../docs/storage.md). Use [GitHub Actions](../docs/container-deployment.md)
for production deployment and the [runbook](../docs/deployment-runbook.md) for
first-install and restore prerequisites.

- [audiobookshelf](audiobookshelf/README.md)
- [authentik](authentik/README.md)
- [calibre-web](calibre-web/README.md)
- [Booksnatch](folio/README.md) (formerly Folio)
- [Codex Remote and Rowanvale](codex-remote/README.md) (separate workflow)
- [cloudflared](cloudflared/README.md)
- [holyarrs](holyarrs/README.md)
- [homepage](homepage/README.md) (planned)
- [jackett](jackett/README.md)
- [prowlarr](prowlarr/README.md)
- [jellyfin](jellyfin/README.md)
- [kids](kids/README.md)
- [lan-proxy](lan-proxy/README.md)
- [monitoring](monitoring/README.md)
- [pihole-monitor](pihole-monitor/README.md)
- [qbittorrent-m920](qbittorrent-m920/README.md)
- [readest](readest/README.md)

## Retired M920 services

Deploy removes the stopped containers for Ollama, Open WebUI, AI Investigator
and its Alertmanager, Happy Coder, Bambu Studio and the audiobook importer.
It preserves volumes, appdata and media. The CYD Audiobookshelf download
helper remains subject to its stop-only policy.

The browser AI and Bambu Studio hostnames and the old torrent import URLs
return HTTP 410. Audiobook import and Discord metadata approval are retired.
Audiobookshelf, Booksnatch, and the main qBittorrent client continue to run.
The [CYD audiobook player project](../hardware/esp32-audiobook/README.md)
was retired on December 7, 2026. Its [download helper](cyd-download/README.md)
provided Wi-Fi browsing and downloads. Existing players can still play audio
from microSD.
