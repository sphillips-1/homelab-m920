# Working on the M920Q

Sean wants desktop and remote sessions to continue each other's work without replaying private conversations. This guide summarizes repository evidence and explicit instructions. A missing detail from an earlier chat remains unknown. Record a preference as Sean's only when he has expressed it.

## Start a session

1. Check `git status -sb` and the latest commit. In a development clone, fetch origin when available and compare with `origin/main`. Preserve local edits and branch work. On a clean, tracking main branch, use `git pull --ff-only` to catch up.
2. Read the [handoff](handoff.md) and [system map](current-state.md). Check recent commits since the recorded baseline. Use [decisions](decisions.md) for rationale, [lessons](lessons-learned.md) for known failures and [roadmap](roadmap.md) for open work.
3. Follow the relevant service README, workflow and scripts. If they disagree, identify the revision under discussion and distinguish configured behavior from observations on the host.

## What to preserve

The [project principles](../README.md) call for recovery from a clean Debian install. Keep the server reproducible, family services usable on their intended networks and persistent libraries safe through upgrades. Use the [architecture](architecture.md), [hardware inventory](hardware-inventory.md) and [network inventory](network-inventory.md) for details that change independently.

## Pass work forward

Update the affected source document first. Summarize significant changes in the handoff with date, evidence, checks, remaining uncertainty and next action. Replace obsolete status and move durable rationale into decisions. Share through Git. Exclude raw chats, private logs, credentials, pairing codes and generated state.
