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
  if [[ ${WHISPLAY_REBOOT_FOR_SPI:-0} != 1 ]]; then
    echo 'Installed and enabled; SPI is unavailable. Use the approved reboot-for-SPI workflow option during maintenance.' >&2
    exit 2
  fi
  command -v raspi-config >/dev/null || { echo 'raspi-config is unavailable.' >&2; exit 1; }
  # Keep the second resolver available before interrupting the primary.
  python3 - <<'PY'
import secrets, socket, struct
ident = secrets.randbelow(65536)
query = struct.pack('!6H', ident, 0x100, 1, 0, 0, 0) + b'\x07example\x03com\x00' + struct.pack('!2H', 1, 1)
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.settimeout(5)
    sock.connect(('192.168.4.44', 53))
    sock.send(query)
    reply = sock.recv(4096)
rid, flags, questions, answers, _, _ = struct.unpack('!6H', reply[:12])
if rid != ident or not flags & 0x8000 or flags & 0x20f or questions != 1 or not answers:
    raise SystemExit('Secondary DNS did not return a valid answer; refusing reboot.')
print('Secondary DNS verified.')
PY
  raspi-config nonint do_spi 0
  if [[ ! -c /dev/spidev0.0 ]]; then
    systemd-run --unit=whisplay-spi-reboot --on-active=30s /usr/bin/systemctl reboot
    echo 'SPI enabled. Reboot scheduled in 30 seconds; verify after boot.'
    exit 0
  fi
fi
systemctl restart whisplay-pihole.service
sleep 3
systemctl is-active --quiet whisplay-pihole.service || { echo 'Dashboard failed to start; inspect its systemd journal.' >&2; exit 1; }
echo 'Whisplay Pi-hole dashboard is active. Physical display and button verification remain manual.'
