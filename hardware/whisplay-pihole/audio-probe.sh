#!/usr/bin/env bash
set -euo pipefail

echo 'Whisplay audio read-only probe'
echo "Kernel: $(uname -r)"
if [[ -e /lib/modules/$(uname -r)/build ]]; then
  echo 'Kernel headers: available'
else
  echo 'Kernel headers: unavailable'
fi
for field in vendor product product_id; do
  path="/proc/device-tree/hat/$field"
  if [[ -r "$path" ]]; then
    printf 'HAT %s: ' "$field"
    tr -d '\0' <"$path"
    printf '\n'
  fi
done
if [[ -r /proc/asound/cards ]]; then
  cat /proc/asound/cards
else
  echo 'ALSA cards: unavailable'
fi
if command -v aplay >/dev/null; then
  aplay -l || true
else
  echo 'aplay: unavailable'
fi
if command -v amixer >/dev/null && [[ -r /proc/asound/cards ]] && grep -qi whisplaysound /proc/asound/cards; then
  amixer -c whisplaysound cget name=speaker || true
else
  echo 'Whisplay speaker mixer: unavailable'
fi
