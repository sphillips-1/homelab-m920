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
