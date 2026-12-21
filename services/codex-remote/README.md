# Codex Remote on the M920

Deploy Codex Remote runs on main when this service or its workflow changes.
The experimental OpenAI CLI waits for ChatGPT login, then starts the managed daemon.
Manual pairing needs its control socket. The container exits for restart if
the daemon stops responding to codex app-server daemon version.
No inbound ports, Docker socket, media or production checkout are mounted.
The home (including credentials) and /workspace persist under
/srv/homelab/appdata/codex-remote. Use a separate clone in /workspace.

From a private SSH session on the M920, sign in with the same account as Android.

    docker exec -it codex-remote codex login --device-auth

Wait for the remote process to start, then check Connections in ChatGPT.
For manual pairing use the short-lived code from

    docker exec -it codex-remote codex remote-control pair

Keep codes out of logs and Git. Revoke access in ChatGPT Connections.

## Rowanvale Codex display

The same container runs king.mjs. Every 45 seconds it reads account/rateLimits/read
through the signed-in CLI and sends the remaining five-hour and weekly percentages
to KING_HOST on UDP 42146. Keep the DHCP lease aligned with the network inventory.
No Windows session or open inbound port is needed. The KCU2 challenge, response
and receipt use HMAC-SHA256. Percentages travel in cleartext on the LAN.

Actions installs infrastructure secret KING_USAGE_KEY (64 hex characters) as
a private file in the persistent node home. Provision the domain-specific key
derived for Rowanvale usage v2. Keep the OTA password on the provisioning PC.
After a board credential rotation, replace the reporting secret and redeploy.
To check freshness, run docker exec codex-remote cat /tmp/king-last-ack.
The file contains only the UTC time of the last verified receipt. If King is
asleep the reporter keeps trying. After 90 seconds without data King shows dashes.

## Approval alerts

The reporter reads loaded thread status from the managed daemon socket every
two seconds. A continuous waitingOnApproval interval in one thread gets one
random KCA1 token. King refreshes silently every 20 seconds and clears on exit
from that state. Very short waits can be missed and overlapping approvals in
one thread share an alert. Only threads running on this daemon are covered.
The watcher never resumes threads, responds to approvals or logs their contents.
Check /tmp/king-approval-watch inside the container for the last completed poll.
