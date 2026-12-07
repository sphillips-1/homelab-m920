# Services

Service directories hold rebuildable configuration and application setup notes.
Keep persistent state under `/srv/homelab/appdata` and media under the paths in
the [storage guide](../docs/storage.md). Use [GitHub Actions](../docs/container-deployment.md)
for production deployment and the [runbook](../docs/deployment-runbook.md) for
first-install and restore prerequisites.

- [ai-investigator](ai-investigator/README.md)
- [audiobookshelf](audiobookshelf/README.md)
- [authentik](authentik/README.md)
- [bambustudio](bambustudio/README.md)
- [calibre-web](calibre-web/README.md)
- [cloudflared](cloudflared/README.md)
- [holyarrs](holyarrs/README.md)
- [homepage](homepage/README.md) (planned)
- [jackett](jackett/README.md)
- [jellyfin](jellyfin/README.md)
- [kids](kids/README.md)
- [lan-proxy](lan-proxy/README.md)
- [local-ai](local-ai/README.md)
- [monitoring](monitoring/README.md)
- [pihole-monitor](pihole-monitor/README.md)
- [qbittorrent-m920](qbittorrent-m920/README.md)
- [readest](readest/README.md)

## Retired M920 services

The Deploy workflow stops Ollama, Open WebUI, AI Investigator and its
Alertmanager, Happy Coder, Bambu Studio, the audiobook importer, and the CYD
Audiobookshelf download helper. Docker restart is disabled for those containers.
Their stopped containers, persistent data and media are retained.

The browser AI and Bambu Studio hostnames and the old torrent import URLs
return HTTP 410. Audiobook import and Discord metadata approval are retired.
Audiobookshelf, Folio, and the main qBittorrent client continue to run.
The [CYD audiobook player project](../hardware/esp32-audiobook/README.md)
was retired on December 7, 2026. Its [download helper](cyd-download/README.md)
provided Wi-Fi browsing and downloads. Existing players can still play audio
from microSD.
