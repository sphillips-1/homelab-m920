#!/usr/bin/env bash
# Run only with explicit maintenance approval after installing the driver.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Root required.' >&2; exit 1; }
module="/lib/modules/$(uname -r)/kernel/sound/soc/codecs/snd-soc-whisplay-soundcard.ko"
[[ -s "$module" && -s /boot/firmware/overlays/whisplay-soundcard.dtbo ]] || {
  echo 'Installed audio module or overlay missing; refusing reboot.' >&2; exit 1;
}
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
    raise SystemExit('Secondary DNS unavailable; refusing reboot.')
print('Secondary DNS verified.')
PY
systemd-run --unit=whisplay-audio-reboot --on-active=30s /usr/bin/systemctl reboot
echo 'Audio reboot scheduled in 30 seconds.'
