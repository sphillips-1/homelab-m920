#!/usr/bin/env bash
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo 'Root is required.' >&2; exit 1; }
source_dir=$(cd "$(dirname "$0")" && pwd)
model=$(tr -d '\0' </proc/device-tree/model)
[[ "$model" == *'Raspberry Pi Zero 2 W'* ]] || { echo "Unexpected Pi model: $model" >&2; exit 1; }
command -v pihole >/dev/null || { echo 'Pi-hole is not installed.' >&2; exit 1; }
if systemctl is-active --quiet whisplay-daemon.service; then
  echo 'The Whisplay daemon owns the hardware; refusing competing GPIO access.' >&2
  exit 1
fi
for file in dashboard.py whisplay.py LICENSE whisplay-pihole.service; do
  [[ -s "$source_dir/$file" ]] || { echo "Missing package file $file" >&2; exit 1; }
done
python3 -m py_compile "$source_dir/dashboard.py" "$source_dir/whisplay.py"

if ! python3 -c 'import PIL, spidev, gpiod' 2>/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y --no-install-recommends python3-pil python3-spidev python3-libgpiod fonts-dejavu-core
fi
python3 -c 'import PIL, spidev, gpiod'

destination=/opt/homelab/whisplay-pihole
install -d -m 0755 "$destination"
install -m 0644 "$source_dir/dashboard.py" "$source_dir/whisplay.py" "$source_dir/LICENSE" "$destination/"
install -m 0644 "$source_dir/whisplay-pihole.service" /etc/systemd/system/whisplay-pihole.service
systemctl daemon-reload
systemctl enable whisplay-pihole.service
if [[ ! -c /dev/spidev0.0 ]]; then
  echo 'Installed and enabled; SPI is unavailable. Enable SPI during a planned maintenance window and reboot manually.' >&2
  exit 2
fi
systemctl restart whisplay-pihole.service
sleep 3
systemctl is-active --quiet whisplay-pihole.service || { echo 'Dashboard failed to start; inspect its systemd journal.' >&2; exit 1; }
echo 'Whisplay Pi-hole dashboard is active. Physical display and button verification remain manual.'
