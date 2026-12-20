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
    readest-db-config
    readest-storage-setup
)

if [[ $EUID -ne 0 && ${1:-} != --verify ]]; then
    echo "Run through the M920 deployment workflow." >&2
    exit 1
fi

if [[ ${1:-} != --verify ]]; then
    existing=$(docker container ls -a --format '{{.Names}}')
    for container in "${containers[@]}"; do
        if grep -Fxq -- "$container" <<< "$existing"; then
            # Never force a running container down or delete its volumes.
            docker container rm "$container"
        fi
    done
    # Keep the existing stop-only policy for the unrelated CYD helper.
    if grep -Fxq cyd-download <<< "$existing"; then
        docker update --restart=no cyd-download
        docker stop --time 60 cyd-download
    fi
fi

remaining=$(docker container ls -a --format '{{.Names}}')
for container in "${containers[@]}"; do
    if grep -Fxq -- "$container" <<< "$remaining"; then
        echo "Retired container still exists: $container" >&2
        exit 1
    fi
done

running=$(docker container ls --format '{{.Names}}')
if grep -Fxq cyd-download <<< "$running"; then
    echo "Retired container is still running: cyd-download" >&2
    exit 1
fi
