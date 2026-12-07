#!/usr/bin/env bash
set -euo pipefail

containers=(
    ai-investigator-alertmanager-1
    ai-investigator-investigator-1
    local-ai-webui
    local-ai-ollama
    happy-coder
    bambustudio
    audiobook-importer
    cyd-download
)

if [[ $EUID -ne 0 && ${1:-} != --verify ]]; then
    echo "Run through the M920 deployment workflow." >&2
    exit 1
fi

if [[ ${1:-} != --verify ]]; then
    existing=$(docker container ls -a --format '{{.Names}}')
    for container in "${containers[@]}"; do
        if grep -Fxq -- "$container" <<< "$existing"; then
            docker update --restart=no "$container"
            docker stop --time 60 "$container"
        fi
    done
fi

running=$(docker container ls --format '{{.Names}}')
for container in "${containers[@]}"; do
    if grep -Fxq -- "$container" <<< "$running"; then
        echo "Retired container is still running: $container" >&2
        exit 1
    fi
done
