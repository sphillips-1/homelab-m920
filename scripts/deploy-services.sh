#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="/opt/homelab"
SERVICES_DIR="${REPO_DIR}/services"

log() {
echo
echo "==> $1"
}

fail() {
echo "ERROR: $1" >&2
exit 1
}

if [[ "${EUID}" -ne 0 ]]; then
fail "Run this script as root."
fi

if [[ ! -d "${SERVICES_DIR}" ]]; then
fail "Services directory not found: ${SERVICES_DIR}"
fi

if ! command -v docker >/dev/null 2>&1; then
fail "Docker is not installed."
fi

if ! docker compose version >/dev/null 2>&1; then
fail "Docker Compose plugin is not installed."
fi

log "Creating persistent directories"

"${REPO_DIR}/scripts/create-directories.sh"

log "Creating Audiobookshelf compatibility links"

"${REPO_DIR}/scripts/create-audiobook-links.sh"

log "Creating Docker network"

if ! docker network inspect homelab >/dev/null 2>&1; then
docker network create homelab
else
echo "Docker network 'homelab' already exists."
fi

deploy_service() {
local service="$1"
local service_dir="${SERVICES_DIR}/${service}"

if [[ ! -d "${service_dir}" ]]; then
    echo "Skipping ${service}: directory does not exist."
    return
fi

if [[ ! -f "${service_dir}/compose.yml" ]] &&
   [[ ! -f "${service_dir}/docker-compose.yml" ]]; then
    echo "Skipping ${service}: no Compose file found."
    return
fi

log "Deploying ${service}"

cd "${service_dir}"

docker compose up -d --remove-orphans

echo "Service '${service}' deployed."

}

deploy_cloudflared() {
local service_dir="${SERVICES_DIR}/cloudflared"
local runtime_config="/srv/homelab/appdata/cloudflared/config.yml"
local desired_mode_file="${REPO_DIR}/config/cloudflared/desired-mode"
local desired_mode
local rendered_config=false

if [[ ! -f "${service_dir}/compose.yml" ]]; then
    echo "Skipping cloudflared: no Compose file found."
    return
fi

if [[ ! -f "${runtime_config}" ]]; then
    echo "Skipping cloudflared: ${runtime_config} has not been created."
    echo "Run sudo bash ${REPO_DIR}/scripts/configure-cloudflared.sh --mode safe first."
    return
fi

if [[ -f "${desired_mode_file}" ]]; then
    desired_mode="$(tr -d '[:space:]' < "${desired_mode_file}")"
    case "${desired_mode}" in
        safe|sso)
            log "Rendering desired Cloudflare Tunnel mode: ${desired_mode}"
            bash "${REPO_DIR}/scripts/configure-cloudflared.sh" --mode "${desired_mode}"
            rendered_config=true
            ;;
        *)
            fail "Unsupported Cloudflare Tunnel desired mode: ${desired_mode}"
            ;;
    esac
fi

log "Deploying cloudflared"
cd "${service_dir}"
docker compose up -d --remove-orphans
if [[ "${rendered_config}" == true ]]; then
    docker compose restart cloudflared
fi
echo "Service 'cloudflared' deployed."
}

deploy_monitoring() {
local service_dir="${SERVICES_DIR}/monitoring"

if [[ ! -f "${service_dir}/compose.yml" ]]; then
    echo "Skipping monitoring: no Compose file found."
    return
fi

log "Deploying monitoring"
cd "${service_dir}"

if [[ -f "${service_dir}/.env" ]]; then
    docker compose --profile agent up -d --remove-orphans
    echo "Monitoring dashboard and container agent deployed."
else
    docker compose up -d --remove-orphans
    echo "Monitoring dashboard deployed without the agent."
    echo "Complete the one-time setup in ${service_dir}/README.md to enable container metrics."
fi
}

deploy_service "authentik"

# The provisioner source is bind-mounted read-only, so Compose does not detect
# Python-only changes as a reason to recreate the otherwise unchanged container.
# Restart it on deployment to load the checked-out server.py.
log "Reloading Authentik invitation provisioner"
docker compose -f "${SERVICES_DIR}/authentik/compose.yml" \
    restart invitation-provisioner

log "Reconciling Authentik invite creator"
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/reconcile-invite-creator.py"

log "Reconciling Status SSO invitation access"
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/reconcile-status-sso.py"

log "Reconciling Authentik Terraform CI permissions"
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/reconcile-authentik-ci-permissions.py"

log "Reconciling Authentik bookshelf branding"
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/reconcile-authentik-branding.py"

deploy_service "audiobookshelf"
# Git replaces bind-mounted files; recreate nginx to pick up the new inodes.
docker compose -f "${SERVICES_DIR}/audiobookshelf/compose.yml" up -d --no-deps --force-recreate --wait --wait-timeout 120 audiobookshelf-gateway
# Retired external phone-notification stack. Preserve private appdata while
# removing these rebuildable containers on upgrades from the former deployment.
for retired_container in book-notifications homelab-apprise homelab-ntfy; do
    if docker container inspect "${retired_container}" >/dev/null 2>&1; then
        docker container rm -f "${retired_container}"
    fi
done
log "Reconciling Audiobookshelf mobile clients"
docker exec -i authentik-invitation-provisioner python - \
    < "${REPO_DIR}/scripts/reconcile-audiobookshelf-clients.py"
deploy_service "calibre-web"
deploy_service "jackett"
deploy_service "prowlarr"
log "Preparing Readest persistent state"
python3 "${REPO_DIR}/scripts/setup-readest.py"
docker compose -f "${SERVICES_DIR}/readest/compose.yml" run --rm --no-deps -T db-config
deploy_service "readest"
docker compose -f "${SERVICES_DIR}/readest/compose.yml" run --rm --no-deps -T minio-setup
docker compose -f "${SERVICES_DIR}/readest/compose.yml" up -d --wait db
docker exec readest-db sh /docker-entrypoint-initdb.d/zz-readest-migrations.sh
docker compose -f "${SERVICES_DIR}/readest/compose.yml" restart gateway
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/reconcile-readest-sso.py"
log "Configuring Jellyfin host-specific LAN and GPU values"
bash "${REPO_DIR}/scripts/configure-jellyfin-host.sh"
if bash "${REPO_DIR}/scripts/check-m920-video-storage.sh"; then
    bash "${REPO_DIR}/scripts/set-media-reserve.sh"
    jellyfin_dir="${SERVICES_DIR}/jellyfin"
    holyarrs_compose=(-f "${SERVICES_DIR}/holyarrs/compose.yml")
    if [[ -s /srv/homelab/appdata/holyarrs-tls/https.conf ]]; then
        holyarrs_compose+=(-f "${SERVICES_DIR}/holyarrs/compose.sso.yml")
    fi
    # Save a consistent copy before replacing a fork container with the upstream image.
    if [[ "$(docker inspect --format '{{.Config.Image}}' holyarrs-holyarrs-1 2>/dev/null || true)" == homelab/holyarrs:* ]]; then
        (
            umask 077
            mkdir -p /srv/homelab/backups
            backup=$(mktemp -d /srv/homelab/backups/holyarrs-fork.XXXXXXXX)
            docker stop holyarrs-holyarrs-1 >/dev/null
            trap 'docker start holyarrs-holyarrs-1 >/dev/null' EXIT
            tar -C /srv/homelab/appdata -czf "${backup}/holyarrs-appdata.tar.gz.partial" holyarrs
            mv "${backup}/holyarrs-appdata.tar.gz.partial" "${backup}/holyarrs-appdata.tar.gz"
            log "Saved HolyArrs appdata in ${backup}"
        )
    fi
    VIDEO_LAN_IP="$(sed -n 's/^JELLYFIN_LAN_IP=//p' "${jellyfin_dir}/.env")" \
        docker compose "${holyarrs_compose[@]}" up -d --wait --wait-timeout 120
      python3 "${REPO_DIR}/scripts/configure-video-qbittorrent-hosts.py"
      # Reattach the gateway whenever qBittorrent gets a new network namespace.
      docker compose "${holyarrs_compose[@]}" up -d --no-deps --force-recreate video-gateway
      docker exec -i authentik-server ak shell \
          < "${REPO_DIR}/scripts/reconcile-video-qbittorrent-sso.py"
    docker compose --env-file "${jellyfin_dir}/.env" \
        -f "${jellyfin_dir}/compose.yml" -f "${jellyfin_dir}/compose.video.yml" \
        up -d --remove-orphans --wait --wait-timeout 120
else
    log "Video storage unavailable, deploying Jellyfin with its existing library mounts"
    deploy_service "jellyfin"
fi
log "Reconciling Jellyfin Intel Quick Sync transcoding"
bash "${REPO_DIR}/scripts/configure-jellyfin-transcoding.sh"
if [[ -f "${SERVICES_DIR}/jellyfin/.intro-skipper.env" ]]; then
    log "Reconciling Jellyfin Intro Skipper"
    bash "${REPO_DIR}/scripts/configure-jellyfin-intro-skipper.sh"
else
    echo "Intro Skipper reconciliation skipped: services/jellyfin/.intro-skipper.env is not configured."
fi
deploy_service "homepage"

# Initial offline-content provisioning is explicit; do not download on every release.
if [[ -f "${SERVICES_DIR}/kids/.env" ]]; then
    deploy_service "kids"
fi

if [[ -f "${SERVICES_DIR}/lan-proxy/.env" ]]; then
    deploy_service "lan-proxy"
fi

log "Configuring M920 qBittorrent and SSO"
docker compose -f "${SERVICES_DIR}/qbittorrent-m920/compose.yml" stop
bash "${REPO_DIR}/scripts/setup-m920-torrent-storage.sh"
python3 "${REPO_DIR}/scripts/configure-m920-qbittorrent.py"
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/reconcile-qbittorrent-sso.py"
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/verify-qbittorrent-sso.py"
bash "${REPO_DIR}/scripts/install-torrent-boot-recovery.sh"
bash "${REPO_DIR}/scripts/recover-torrent-stack.sh"
deploy_monitoring
if [[ -s /srv/homelab/appdata/monitoring/pihole/discord-webhook.url ]]; then
    webhook=/srv/homelab/appdata/monitoring/pihole/discord-webhook.url
    install -d -m 0700 -o "$(stat -c %u "${webhook}")" -g "$(stat -c %g "${webhook}")" \
        /srv/homelab/appdata/monitoring/pihole2/state
    # Refresh file bind mounts after Git updates or webhook rotation.
    docker compose -f "${SERVICES_DIR}/pihole-monitor/compose.yml" up -d --force-recreate --remove-orphans
fi
log "Reconciling Beszel native Authentik SSO"
python3 "${REPO_DIR}/scripts/configure-beszel-sso.py"

log "Reconciling and checking HolyArrs public SSO"
# Only the server shares the gateway network for the readiness check.
docker exec -i authentik-server ak shell \
    < "${REPO_DIR}/scripts/reconcile-holyarrs-public-sso.py"

log "Reconciling restricted Goblin Camp SSO"
docker exec -i authentik-worker ak shell \
    < "${REPO_DIR}/scripts/reconcile-goblin-camp-sso.py"

deploy_cloudflared

log "Removing retired containers"
bash "${REPO_DIR}/scripts/retire-services.sh"

log "Service deployment complete"

echo
echo "Running containers:"
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
