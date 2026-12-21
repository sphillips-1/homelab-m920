# Codex Remote on the M920

Deploy Codex Remote runs on main when this service or its workflow changes.
The experimental OpenAI CLI waits for ChatGPT login, then starts the managed daemon.
Manual pairing needs its control socket. The container exits for restart if
the daemon stops responding to codex app-server daemon version.
Only the King UDP listener is published on the private LAN. No Docker socket, media or production checkout is mounted.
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
to the most recent authenticated King address on UDP 42146. King sends a KCB1
beacon every 15 seconds to 192.168.4.27 UDP 42146. Reject unsigned beacons and
addresses that differ from the source. Pause polling after 60 seconds of silence
and resume on the next beacon. No Windows session or fixed King lease is needed. The KCU2 challenge, response
and receipt use HMAC-SHA256. Percentages travel in cleartext on the LAN.

Actions installs infrastructure secret KING_USAGE_KEY (64 hex characters) as
a private file in the persistent node home. Provision the domain-specific key
derived for Rowanvale usage v2. Keep the OTA password on the provisioning PC.
After a board credential rotation, replace the reporting secret and redeploy.
To check freshness, run docker exec codex-remote cat /tmp/king-last-ack.
The file contains only the UTC time of the last verified receipt. If King is
asleep the reporter keeps trying. After 90 seconds without data King shows dashes.
