#!/bin/sh
set -eu

# Keep authenticated access from HolyArrs on 8088. Only loopback requests
# from the SSO gateway can use qBittorrent without its own login.
conf=/config/qBittorrent/qBittorrent.conf
[ -s "$conf" ] || exit 0
tmp=$(mktemp "$conf.webui.XXXXXX")
trap 'rm -f "$tmp"' EXIT
cp -p "$conf" "$tmp"
awk '
/^\[/ { section = ($0 == "[Preferences]") }
section && (index($0,"WebUI\\LocalHostAuth=")==1 || index($0,"WebUI\\AuthSubnetWhitelistEnabled=")==1 || index($0,"WebUI\\ServerDomains=")==1) { next }
{ print }
section && /^\[/ {
    found = 1
    print "WebUI\\LocalHostAuth=false"
    print "WebUI\\AuthSubnetWhitelistEnabled=false"
    # Quote the semicolon-separated string for the Qt INI reader.
    print "WebUI\\ServerDomains=\"video-torrents.shelfgoblin.dev;qbittorrent-video;holyarrs-qbittorrent-video-1;localhost;127.0.0.1\""
}
END { if (!found) exit 1 }
' "$conf" > "$tmp"
if ! cmp -s "$tmp" "$conf"; then mv "$tmp" "$conf"; fi
