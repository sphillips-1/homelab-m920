# Homelab M920Q Agent Guide

This repository manages the primary Lenovo ThinkCentre M920Q Homelab server.

## Source of truth

Treat this repository as the authoritative source for server configuration and deployment logic.

Do not assume a generic Docker Compose layout when modifying this repository. Follow the structure already established here.

## Storage boundary

Rebuildable infrastructure belongs under `/opt/homelab`.

Persistent state belongs under `/srv/homelab`.

- `/srv/homelab/appdata` — application state
- `/srv/homelab/media` — media
- `/srv/homelab/backups` — backups

Never commit application databases, media, generated metadata, credentials, or other machine-specific state.

## Change expectations

- Merging a PR into main is approval to deploy its reviewed changes through GitHub Actions. Follow the [deployment runbook](docs/deployment-runbook.md), honor environment gates, and verify completion. Do not deploy directly over SSH.

- Prefer idempotent scripts.
- Make scripts safe to run more than once where practical.
- Document architectural changes.
- Avoid hard-coding secrets.
- Preserve existing deployment conventions unless there is a documented reason to change them.

## Network addresses

Consult [docs/network-inventory.md](docs/network-inventory.md) for known host IP addresses before asking the user or using addresses from older examples. Update that inventory when an address changes.

## Shared session context

At startup read [context](docs/context.md), [handoff](docs/handoff.md) and [current state](docs/current-state.md). Check the branch and recent changes before relying on the snapshot.

For substantive work, update affected guides and the handoff with checks and remaining work. Record significant rationale in [decisions](docs/decisions.md), reusable fixes in [lessons learned](docs/lessons-learned.md) and outstanding plans in the [roadmap](docs/roadmap.md). Keep secrets, raw chats and machine state out of Git.
