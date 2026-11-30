#!/usr/bin/env bash
set -euo pipefail

stage=$1
app=/opt/cyd/server/raspberry-pi
sudo -n install -d -m 0755 "$app"
sudo -n python3 -m venv "$app/.venv"
sudo -n "$app/.venv/bin/python" -m pip install --disable-pip-version-check -r "$stage/requirements.txt"
sudo -n install -d -m 0755 "$app/cyd_world"
sudo -n install -m 0644 "$stage"/cyd_world/*.py "$stage"/cyd_world/*.json "$app/cyd_world/"
sudo -n install -m 0644 "$stage/systemd/cyd-world.service" /etc/systemd/system/cyd-world.service
if ! getent passwd cyd-world >/dev/null; then
  # D-Bus needs a resolvable local UID for the timedatectl clock probe.
  sudo -n systemctl stop cyd-world.service
  sudo -n useradd --system --no-create-home --shell /usr/sbin/nologin cyd-world
fi
sudo -n install -d -m 0755 /etc/systemd/system/cyd-world.service.d
sudo -n tee /etc/systemd/system/cyd-world.service.d/lan.conf >/dev/null <<'EOF'
[Service]
ExecStart=
ExecStart=/opt/cyd/server/raspberry-pi/.venv/bin/python -m cyd_world api --advertise-ip 192.168.4.21
EOF
sudo -n systemctl daemon-reload
sudo -n systemctl enable cyd-world.service
sudo -n systemctl restart cyd-world.service

install -d -m 0755 "$HOME/.config/systemd/user" "$HOME/.config/autostart"
install -m 0644 "$stage/systemd/cyd-camp.service" "$HOME/.config/systemd/user/"
install -m 0644 "$stage/systemd/cyd-camp.desktop" "$HOME/.config/autostart/"
systemctl --user daemon-reload
if systemctl --user show-environment | grep -E '^(DISPLAY|WAYLAND_DISPLAY)=' >/dev/null; then
  systemctl --user restart cyd-camp.service
fi

curl --fail --silent --show-error --retry 5 --retry-connrefused \
  http://127.0.0.1:8000/api/v1/time |
  "$app/.venv/bin/python" -c 'import json, sys; status = json.load(sys.stdin); print(status); sys.exit(0 if status["clock_synchronized"] else 1)'
