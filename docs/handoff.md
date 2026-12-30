# Session handoff

## 2026-12-21 · HolyArrs SSO

Based on 6a0d821. The LAN launcher reached Authentik, while the raw public
upstream redirected the tile path to /login. Route both through the tracked
Nginx launcher. Verify Actions and the authenticated return from Authentik
on both networks. See [HolyArrs](../services/holyarrs/README.md).

## Updating this file

Replace the current entry when work changes hands. Include the date, goal, revision or workflow run, completed checks, unverified assumptions and next action. Keep longer history in Git and link to durable decisions.

## Upstream app checks

Based on 3a4b0c86. See the deployment runbook for GitHub permissions and
Discord secret setup. Node tests and actionlint passed. After merge, run
Upstream apps manually and verify PR creation, registry access and delivery.

## Discord release notes

New app PR notifications include review and release links plus a bounded
preview. Five Node tests passed. Verify rendering on the next new app PR.

## M920 merge approval

Deploy and Codex Remote share the same owner-merge check. Ten Node tests
and actionlint passed. Historical replays selected the ordinary route for
PR #46, the image route for #40 and protected review for #45 after a cancelled
parent. Verify both workflows and existing service credentials on rollout.
