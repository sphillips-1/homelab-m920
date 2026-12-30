#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

export FOLIO_PUBLIC_URL=https://booksnatch.shelfgoblin.dev
export FOLIO_AUTHENTIK_ISSUER=https://auth.shelfgoblin.dev/application/o/folio/
export FOLIO_QBIT_USER=admin
export FOLIO_AUTHENTIK_ADMIN_SCOPE=folio_admin

export FOLIO_DEFAULT_HOLYARRS_MEDIA=${FOLIO_HOLYARRS_MEDIA:-true}
export FOLIO_DEFAULT_HOLYARRS_MEDIA_PATH=${FOLIO_HOLYARRS_MEDIA_PATH:-}
export FOLIO_DEFAULT_REIMPORT_AUDIOBOOKS=${FOLIO_REIMPORT_AUDIOBOOKS:-false}
saved_storage=$(docker run --rm --network none --user 0:0 \
  --mount type=bind,source=/srv/homelab/appdata,target=/appdata,readonly \
  --mount "type=bind,source=$PWD/storage-settings.mjs,target=/storage-settings.mjs,readonly" \
  node:24-alpine node --input-type=module -e '
    import { existsSync } from "node:fs";
    import { DatabaseSync } from "node:sqlite";
    import { readStorageSettings } from "/storage-settings.mjs";
    const path = "/appdata/folio/folio.sqlite";
    if (!existsSync(path)) console.log("null");
    else {
      const db = new DatabaseSync(path, { readOnly: true });
      db.exec("PRAGMA busy_timeout = 5000");
      console.log(JSON.stringify(readStorageSettings(db)));
      db.close();
    }
  ')
if [[ "$saved_storage" != null ]]; then
  FOLIO_HOLYARRS_MEDIA=$(jq -r '.enabled' <<< "$saved_storage")
  FOLIO_HOLYARRS_MEDIA_PATH=$(jq -er '.source' <<< "$saved_storage")
  FOLIO_REIMPORT_AUDIOBOOKS=$(jq -r '.reimport' <<< "$saved_storage")
  export FOLIO_HOLYARRS_MEDIA FOLIO_HOLYARRS_MEDIA_PATH FOLIO_REIMPORT_AUDIOBOOKS
  echo "Using storage settings saved by a Folio administrator."
fi

compose=(docker compose --project-name folio -f compose.yaml -f compose.m920.yaml)
case "${FOLIO_HOLYARRS_MEDIA:-true}" in
  true)
    bash ../../scripts/check-m920-video-storage.sh
    media_root=/srv/homelab/video-data/media
    requested_path=${FOLIO_HOLYARRS_MEDIA_PATH:-"$media_root/audiobooks/Books"}
    shared_path=$(realpath -e -- "$requested_path")
    if [[ "$shared_path" != "$media_root/"* || ! -d "$shared_path" ||
          $(findmnt -rn -T "$shared_path" -o TARGET) != /srv/homelab/video-data ]]; then
      echo "HolyArrs media must be a directory on the m920 video-data media filesystem." >&2
      exit 1
    fi
    export FOLIO_HOLYARRS_MEDIA_PATH="$shared_path"
    compose+=(-f compose.holyarrs.yaml)
    ;;
  false) ;;
  *)
    echo "FOLIO_HOLYARRS_MEDIA must be true or false." >&2
    exit 1
    ;;
esac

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
    mkdir -p /appdata/folio /appdata/folio-qbittorrent /appdata/folio-deploy /media/folio/library/.downloads /media/folio/library/holyarrs-audiobooks /media/folio/downloads
    mkdir -p /media/audiobooks/Books/Folio /media/folio/library/audiobooks
    chmod 0755 /media/audiobooks/Books/Folio
    chown 1000:1000 /media/audiobooks/Books/Folio /appdata/folio /media/folio/library /media/folio/downloads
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

# Merged releases reuse the configured token. Only protected runs rotate it.
if [[ ${PRESERVE_HARDCOVER:-false} == true ]]; then
  FOLIO_HARDCOVER_TOKEN=$(docker exec folio-folio-1 printenv FOLIO_HARDCOVER_TOKEN)
  if [[ -z $FOLIO_HARDCOVER_TOKEN ]]; then
    echo 'Missing Hardcover configuration. Run protected Deploy to provision it.' >&2
    exit 1
  fi
  printf '::add-mask::%s\n' "$FOLIO_HARDCOVER_TOKEN"
  export FOLIO_HARDCOVER_TOKEN
fi

node .github/verify-deployment.mjs preflight
"${compose[@]}" config --quiet
docker run --rm --network none --user 0:0 \
  --mount type=bind,source=/srv/homelab/appdata/folio,target=/source,readonly \
  --mount type=bind,source=/srv/homelab/backups,target=/backups \
  --mount "type=bind,source=$PWD/folio-backup.mjs,target=/folio-backup.mjs,readonly" \
  node:24-alpine sh -ec '
    if [ -f /source/folio.sqlite ]; then
      umask 077
      mkdir -p /backups/folio
      snapshot=$(mktemp -d /backups/folio/pre-deploy-XXXXXXXX)
      node /folio-backup.mjs backup /source "$snapshot/database"
      printf "Folio database backup: %s\n" "$snapshot/database"
    fi
  '
"${compose[@]}" up --build --detach --wait --wait-timeout 90
folio_import_dir=$("${compose[@]}" exec -T folio sh -ec 'test -w /data/media/audiobooks; stat -c "%d:%i" /data/media/audiobooks')
abs_import_dir=$(docker exec audiobookshelf stat -c '%d:%i' /audiobooks/Books/Folio)
if [[ "$folio_import_dir" != "$abs_import_dir" ]]; then
  echo "Folio and Audiobookshelf see different audiobook import directories." >&2
  exit 1
fi
echo "Folio and Audiobookshelf share the Folio audiobook import directory."
if [[ ${FOLIO_HOLYARRS_MEDIA:-true} == true ]]; then
  container=$("${compose[@]}" ps -q folio)
  docker inspect --format '{{json .Mounts}}' "$container" |
    jq -e --arg path "$FOLIO_HOLYARRS_MEDIA_PATH" '
      any(.[]; .Source == $path and .Destination == "/data/media/holyarrs-audiobooks" and .RW == false)
    ' >/dev/null
  "${compose[@]}" exec -T folio node --input-type=module -e '
    import { access, opendir } from "node:fs/promises";
    import { constants } from "node:fs";
    const path = "/data/media/holyarrs-audiobooks";
    await access(path, constants.R_OK | constants.X_OK);
    const directory = await opendir(path);
    await directory.read();
    await directory.close();
    console.log("Folio can read the HolyArrs audiobook volume through its read-only mount.");
  '
fi
node .github/verify-deployment.mjs live
"${compose[@]}" exec -T folio node --input-type=module -e '
  import { downloader } from "./downloader.mjs";
  await downloader.info("0000000000000000000000000000000000000000");
  console.log("Folio authenticated to qBittorrent over the private Compose network.");
'



if [[ ${FOLIO_HOLYARRS_MEDIA:-true} == true ]]; then
  pending=$("${compose[@]}" exec -T folio node import-audiobooks.mjs --pending)
  if [[ "$pending" == yes || ${FOLIO_REIMPORT_AUDIOBOOKS:-false} == true ]]; then
    docker run --rm --network none --user 0:0 \
      --mount type=bind,source=/srv/homelab/appdata/audiobookshelf,target=/catalog,readonly \
      --mount "type=bind,source=$PWD/deploy/read-audiobookshelf-catalog.mjs,target=/read-catalog.mjs,readonly" \
      node:24-alpine node /read-catalog.mjs |
      "${compose[@]}" exec -T folio node import-audiobooks.mjs
  fi
fi
