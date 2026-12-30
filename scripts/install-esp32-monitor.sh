#!/usr/bin/env bash
set -euo pipefail

# Run as the SSH user, not root: it already has Docker monitoring access.
[[ ${EUID} -ne 0 ]] || { echo 'Run as your normal Docker-enabled user.' >&2; exit 1; }
source_dir=/opt/homelab/services/esp32-monitor
[[ -f "$source_dir/monitor.py" ]] || { echo 'Missing monitor source.' >&2; exit 1; }
install -d -m 0700 "$HOME/.config/systemd/user"
ln -sfn "$source_dir/esp32-monitor.service" "$HOME/.config/systemd/user/esp32-monitor.service"
systemctl --user daemon-reload
systemctl --user enable esp32-monitor.service
systemctl --user restart esp32-monitor.service
if [[ $(loginctl show-user "$USER" -p Linger --value) != yes ]]; then
    echo "Run: sudo loginctl enable-linger $USER"
    exit 1
fi
systemctl --user is-active esp32-monitor.service
