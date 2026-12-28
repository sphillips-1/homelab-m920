#!/usr/bin/env bash
# Install the pinned PiSugar machine driver without changing default ALSA output
# or enabling the vendor's automatic microphone warmup service.
set -euo pipefail
[[ $EUID -eq 0 && $# -eq 1 ]] || { echo 'Run as root with a driver source directory.' >&2; exit 1; }
src=$1
model=$(tr -d '\0' </proc/device-tree/model)
[[ "$model" == *'Raspberry Pi Zero 2 W'* ]] || { echo 'Unexpected Pi model.' >&2; exit 1; }
[[ -r /proc/device-tree/hat/vendor && -r /proc/device-tree/hat/product ]] || { echo 'HAT not identified.' >&2; exit 1; }
[[ $(tr -d '\0' </proc/device-tree/hat/vendor) == PiSugar && $(tr -d '\0' </proc/device-tree/hat/product) == 'Whisplay HAT' ]] || {
  echo 'Unexpected HAT identity.' >&2; exit 1;
}
kernel=$(uname -r)
[[ -d /lib/modules/$kernel/build ]] || { echo 'Matching kernel headers are required.' >&2; exit 1; }
boot=/boot/firmware/config.txt
overlays=/boot/firmware/overlays
[[ -f "$boot" && -d "$overlays" ]] || { echo 'Unsupported boot layout.' >&2; exit 1; }
if grep -Eq '^dtoverlay=(wm8960|es8389)' "$boot"; then
  echo 'A conflicting audio overlay is configured; review it before installing.' >&2; exit 1
fi
for tool in make gcc dtc depmod aplay amixer; do
  if ! command -v "$tool" >/dev/null; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y --no-install-recommends make gcc device-tree-compiler kmod alsa-utils
    break
  fi
done
make -C "$src"
dtc -I dts -O dtb -@ -o "$src/whisplay-soundcard.dtbo" "$src/dts/whisplay-soundcard.dts"
backup="/var/backups/whisplay-pihole-audio/$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 0700 "$backup"
cp -a "$boot" "$backup/config.txt"
module_dir="/lib/modules/$kernel/kernel/sound/soc/codecs"
for file in "$overlays/whisplay-soundcard.dtbo" "$module_dir/snd-soc-whisplay-soundcard.ko"; do
  if [[ -f "$file" ]]; then cp -a "$file" "$backup/$(basename "$file")"; fi
done
install -d "$module_dir"
install -m 0644 "$src/snd-soc-whisplay-soundcard.ko" "$module_dir/"
depmod -a
install -m 0644 "$src/whisplay-soundcard.dtbo" "$overlays/"
# PiSugar's installer relies on HAT EEPROM overlay loading when detected.
python3 - "$boot" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
lines = path.read_text().splitlines()
lines = [line for line in lines if not line.strip().startswith('dtoverlay=whisplay-soundcard')]
lines.extend(['', '[all]', 'dtparam=i2c_arm=on', 'dtparam=i2s=on'])
path.write_text('\n'.join(lines) + '\n')
PY
echo "Whisplay audio driver and boot overlay installed. Backup: $backup"
