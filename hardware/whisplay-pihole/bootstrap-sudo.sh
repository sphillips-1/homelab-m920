#!/usr/bin/env bash
# Run interactively over SSH as admin. HELPER_BASE64 is supplied by the operator.
set -euo pipefail
[[ $(id -un) == admin ]] || { echo 'Run as admin.' >&2; exit 1; }
[[ -n ${HELPER_BASE64:-} ]] || { echo 'Missing helper.' >&2; exit 1; }
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
printf '%s' "$HELPER_BASE64" | base64 -d >"$scratch/receiver"
cat >"$scratch/sudoers" <<'EOF'
admin ALL=(root) NOPASSWD: /usr/local/sbin/whisplay-pihole-receive ""
EOF
sudo -v
sudo visudo -cf "$scratch/sudoers"
sudo install -o root -g root -m 0755 "$scratch/receiver" /usr/local/sbin/whisplay-pihole-receive
sudo install -o root -g root -m 0440 "$scratch/sudoers" /etc/sudoers.d/whisplay-pihole

mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"
key='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEPhGs5p1Qq3qTXdpYU4HXRuOJ5U5gCIh/qAiYO6X+gf'
entry="restrict,command=\"/usr/bin/sudo -n /usr/local/sbin/whisplay-pihole-receive\" $key homelab-actions-whisplay-pihole1"
python3 - "$HOME/.ssh/authorized_keys" "$key" "$entry" <<'PY'
from pathlib import Path
import sys
path, key, entry = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
lines = path.read_text().splitlines()
lines = [line for line in lines if key not in line]
path.write_text('\n'.join([*lines, entry]) + '\n')
PY
chmod 600 "$HOME/.ssh/authorized_keys"
echo 'Whisplay deployment helper and restricted SSH key configured.'
