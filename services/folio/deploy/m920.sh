#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

export FOLIO_PUBLIC_URL=https://folio.shelfgoblin.dev
export FOLIO_AUTHENTIK_ISSUER=https://auth.shelfgoblin.dev/application/o/folio/
export FOLIO_QBIT_USER=admin

docker network inspect homelab >/dev/null
oidc_config=$(docker exec -i authentik-worker ak shell < deploy/reconcile-authentik.py |
  sed -n 's/^FOLIO_OIDC_CONFIG=//p')
FOLIO_AUTHENTIK_CLIENT_ID=$(jq -er '.client_id | strings | select(length > 0)' <<< "$oidc_config")
FOLIO_AUTHENTIK_CLIENT_SECRET=$(jq -er '.client_secret | strings | select(length > 0)' <<< "$oidc_config")
export FOLIO_AUTHENTIK_CLIENT_ID FOLIO_AUTHENTIK_CLIENT_SECRET
unset oidc_config
printf '::add-mask::%s\n' "$FOLIO_AUTHENTIK_CLIENT_SECRET"

FOLIO_QBIT_PASSWORD=$(docker run --rm --network none --user 0:0 \
  --mount type=bind,source=/srv/homelab/appdata,target=/appdata \
  --mount type=bind,source=/srv/homelab/media,target=/media \
  node:24-alpine sh -ec '
    umask 077
    mkdir -p /appdata/folio /appdata/folio-qbittorrent /appdata/folio-deploy /media/folio/library/.downloads /media/folio/downloads
    chown 1000:1000 /appdata/folio /media/folio/library /media/folio/downloads
    chmod 0750 /media/folio
    chown 1000:1000 /media/folio
    chmod 0750 /appdata/folio-qbittorrent
    chown 1000:1000 /appdata/folio-qbittorrent
    node -e "
      const fs = require(\"node:fs\");
      const file = \"/appdata/folio-deploy/qbittorrent-password\";
      if (!fs.existsSync(file)) {
        const value = require(\"node:crypto\").randomBytes(32).toString(\"hex\");
        fs.writeFileSync(file, value, { flag: \"wx\", mode: 0o600 });
      }
      process.stdout.write(fs.readFileSync(file, \"utf8\"));
    "
  ')
[[ "$FOLIO_QBIT_PASSWORD" =~ ^[a-f0-9]{64}$ ]]
export FOLIO_QBIT_PASSWORD
printf '::add-mask::%s\n' "$FOLIO_QBIT_PASSWORD"

compose=(docker compose --project-name folio -f compose.yaml -f compose.m920.yaml)
node .github/verify-deployment.mjs preflight
"${compose[@]}" config --quiet
"${compose[@]}" up --build --detach --wait --wait-timeout 90
node .github/verify-deployment.mjs live
"${compose[@]}" exec -T folio node --input-type=module -e '
  import { downloader } from "./downloader.mjs";
  await downloader.info("0000000000000000000000000000000000000000");
  console.log("Folio authenticated to qBittorrent over the private Compose network.");
'
