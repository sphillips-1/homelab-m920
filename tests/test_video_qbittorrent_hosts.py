import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "posix", "requires POSIX shell")
class VideoQbittorrentHostsTest(unittest.TestCase):
    def test_init_quotes_domains_and_is_idempotent(self):
        source = (ROOT / "services/holyarrs/init/video-webui.sh").read_text()
        with tempfile.TemporaryDirectory() as directory:
            conf = Path(directory) / "qBittorrent.conf"
            conf.write_text("[Preferences]\nWebUI\\ServerDomains=old\n[Other]\nValue=keep\n")
            script = Path(directory) / "init.sh"
            script.write_text(source.replace("conf=/config/qBittorrent/qBittorrent.conf", f"conf='{conf}'"))
            subprocess.run(["sh", str(script)], check=True)
            first = conf.read_text()
            self.assertIn('WebUI\\ServerDomains="video-torrents.shelfgoblin.dev;qbittorrent-video;holyarrs-qbittorrent-video-1;localhost;127.0.0.1"', first)
            self.assertIn("[Other]\nValue=keep", first)
            subprocess.run(["sh", str(script)], check=True)
            self.assertEqual(first, conf.read_text())
