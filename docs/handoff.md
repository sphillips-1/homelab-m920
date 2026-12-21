# Session handoff

## 2026-12-20 · Shared context for desktop and M920

**Goal.** Sean wants the same system knowledge available to future sessions on both machines. Start with [context](context.md). The six guides summarize repository history and instructions available during this session. Earlier private threads were unavailable.

**Baseline.** Reviewed main at `d8d64f67`. The service and display documentation refresh in `6f3d9937` followed the Rowanvale allowance reporter in `f8e6b205`. Approval notifications added in `57d51efe` were subsequently reverted. Preserve that distinction when investigating the display.

**Scope.** This change covers documentation and agent instructions only. Live container health, the deployed revision and the contents of the remote workspace were not verified.

**Next remote session.** In the development clone under /workspace, check the branch and compare with origin/main. Confirm that AGENTS.md points here and read the [system map](current-state.md). For a stale or divergent checkout, preserve local work and inspect the upstream guide with `git show origin/main:docs/context.md` after fetching.

## Updating this file

Replace the current entry when work changes hands. Include the date, goal, revision or workflow run, completed checks, unverified assumptions and next action. Keep longer history in Git and link to durable decisions.
