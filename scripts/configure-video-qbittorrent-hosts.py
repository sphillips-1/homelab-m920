#!/usr/bin/env python3
"""Reconcile the video WebUI host allowlist without restarting the downloader."""

import json
import subprocess

CONTAINER = "holyarrs-qbittorrent-video-1"
BASE = "http://127.0.0.1:8088/api/v2/"
DOMAINS = "video-torrents.shelfgoblin.dev;qbittorrent-video;holyarrs-qbittorrent-video-1;localhost;127.0.0.1"


def request(path, *args):
    return subprocess.check_output(
        ["docker", "exec", CONTAINER, "curl", "--fail", "--silent", "--show-error",
         *args, BASE + path], text=True
    )


def main():
    preferences = json.loads(request("app/preferences"))
    if preferences.get("web_ui_domain_list") != DOMAINS:
        request("app/setPreferences", "--data-urlencode",
                "json=" + json.dumps({"web_ui_domain_list": DOMAINS}))
    preferences = json.loads(request("app/preferences"))
    if preferences.get("web_ui_domain_list") != DOMAINS:
        raise RuntimeError("Video qBittorrent host allowlist was not applied")
    if not preferences.get("web_ui_host_header_validation_enabled"):
        raise RuntimeError("Video qBittorrent host validation must remain enabled")
    print("Video qBittorrent host allowlist verified.")


if __name__ == "__main__":
    main()
