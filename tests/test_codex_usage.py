import importlib.util
import hmac
import json
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/esp32-monitor'))
import codex_usage
import monitor


class UsageTests(unittest.TestCase):
    def test_live_cli_windows(self):
        result = {'rateLimitsByLimitId': {'codex': {
            'primary': {'windowDurationMins': 300, 'usedPercent': 6, 'resetsAt': 200},
            'secondary': {'windowDurationMins': 10080, 'usedPercent': 5, 'resetsAt': 300}}}}
        self.assertEqual(codex_usage.live_remaining(result, 100), (94, 95))
        self.assertEqual(codex_usage.live_remaining(result, 200), (-1, 95))
        self.assertIsNone(codex_usage.live_remaining({'rateLimits': {'limitId': 'other'}}, 100))
        self.assertIsNone(codex_usage.live_remaining(None, 100))

    def test_live_cli_legacy_response(self):
        result = {'rateLimits': {'primary': {
            'windowDurationMins': 300, 'usedPercent': 100, 'resetsAt': 200}}}
        self.assertEqual(codex_usage.live_remaining(result, 100), (0, -1))

    def test_windows_and_expiry(self):
        limits = {'primary': {'window_minutes': 300, 'used_percent': 23, 'resets_at': 200},
                  'secondary': {'window_minutes': 10080, 'used_percent': 50, 'resets_at': 90}}
        self.assertEqual(codex_usage.remaining(limits, 100), (77, -1))

    def test_latest_event(self):
        now = 1700000000
        event = {'type': 'event_msg', 'timestamp': datetime.fromtimestamp(now - 5, timezone.utc).isoformat(),
                 'payload': {'type': 'token_count', 'rate_limits': {'limit_id': 'codex',
                 'primary': {'window_minutes': 300, 'used_percent': 25, 'resets_at': now + 10}}}}
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, 'session.jsonl').write_text(json.dumps(event) + '\n')
            # File modification time must fall within the scan window.
            import os
            os.utime(Path(directory, 'session.jsonl'), (now, now))
            self.assertEqual(codex_usage.latest([directory], now), (75, -1))

    def test_signed_push(self):
        key = b'x' * 32
        body = b'{"timestamp":100,"values":[70,-1]}'
        signature = hmac.digest(key, body, 'sha256').hex()
        self.assertEqual(monitor.accept_usage(body, signature, key, 100), (100, [70, -1]))
        self.assertIsNone(monitor.accept_usage(body, signature, key, 200))
        self.assertIsNone(monitor.accept_usage(body, 'bad', key, 100))


if __name__ == '__main__':
    unittest.main()
