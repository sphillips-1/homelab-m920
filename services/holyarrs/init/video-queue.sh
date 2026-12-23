#!/bin/sh
set -eu

conf=/config/qBittorrent/qBittorrent.conf
# Let the image bootstrap a new profile before managing it.
[ -s "$conf" ] || exit 0
tmp=$(mktemp "$conf.queue.XXXXXX")
trap 'rm -f "$tmp"' EXIT
cp -p "$conf" "$tmp"
awk '
/^\[/ { section = ($0 == "[BitTorrent]") }
section && /^Session\\(QueueingSystemEnabled|IgnoreSlowTorrentsForQueueing|SlowTorrentsInactivityTimer)=/ { next }
{ print }
section && /^\[/ { found = 1; policy() }
END { if (!found) { print "[BitTorrent]"; policy() } }
function policy() {
    print "Session\\QueueingSystemEnabled=true"
    print "Session\\IgnoreSlowTorrentsForQueueing=true"
    print "Session\\SlowTorrentsInactivityTimer=300"
}
' "$conf" > "$tmp"
if ! cmp -s "$tmp" "$conf"; then
    mv "$tmp" "$conf"
fi
