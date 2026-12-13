#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

storage=/srv/homelab/storage
uuid=4c746df8-53bf-4717-a4ce-40b3b7e90ed2
device=/dev/disk/by-uuid/$uuid
percent=1

if [[ $(findmnt -rn -M "$storage" -o UUID,FSTYPE) != "$uuid ext4" ||
      $(findmnt -rn -M "$storage" -o SOURCE) != "$(readlink -e "$device")" ||
      $(stat -c %d "$storage") == "$(stat -c %d /)" ]] ||
   ! findmnt -rn -M "$storage" -O rw >/dev/null; then
    echo 'Refusing to change the reserve on an unexpected or read-only mount.' >&2
    exit 1
fi

header=$(tune2fs -l "$device")
blocks=$(awk '/^Block count:/ {print $NF}' <<< "$header")
reserved=$(awk '/^Reserved block count:/ {print $NF}' <<< "$header")
[[ $blocks =~ ^[1-9][0-9]+$ && $reserved =~ ^[0-9]+$ ]] || exit 1
target=$((blocks * percent / 100))
if (( reserved != target )); then
    echo "Media SSD reserved blocks $reserved -> $target"
    tune2fs -r "$target" "$device"
    actual=$(tune2fs -l "$device" | awk '/^Reserved block count:/ {print $NF}')
    [[ $actual == "$target" ]] || exit 1
fi
