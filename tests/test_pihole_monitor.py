import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('monitor', Path(__file__).resolve().parents[1] / 'services/pihole-monitor/monitor.py')
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


class TransitionTests(unittest.TestCase):
    def test_second_server_identified_and_state_independent(self):
        primary, secondary, messages = {}, {}, []
        with patch.object(monitor, 'DNS_NAME', 'Pi-hole 2'), patch.object(monitor, 'DNS_SERVER', '192.168.4.44'):
            for _ in range(monitor.THRESHOLD):
                monitor.step(secondary, False, messages.append)
                monitor.step(primary, True, messages.append)
            self.assertEqual(len(messages), 1)
            self.assertIn('Pi-hole 2 DNS outage: 192.168.4.44', messages[0])
            self.assertFalse(primary.get('outage_notified', False))
            monitor.step(secondary, True, messages.append)
            self.assertIn('Pi-hole 2 DNS recovered: 192.168.4.44', messages[1])

    def test_threshold_no_duplicates_and_recovery(self):
        state, messages = {}, []
        for _ in range(2):
            monitor.step(state, False, messages.append)
        self.assertEqual(messages, [])
        monitor.step(state, False, messages.append)
        restored = dict(state)  # State retained across restart.
        monitor.step(restored, False, messages.append)
        self.assertEqual(len(messages), 1)
        monitor.step(restored, True, messages.append)
        monitor.step(restored, True, messages.append)
        self.assertEqual(len(messages), 2)
        self.assertFalse(restored['outage_notified'])

    def test_failed_delivery_retried(self):
        state = {'failures': 2}
        def fail(_):
            raise OSError('unavailable')
        with self.assertRaises(OSError):
            monitor.step(state, False, fail)
        self.assertFalse(state.get('outage_notified', False))
        messages = []
        monitor.step(state, False, messages.append)
        with self.assertRaises(OSError):
            monitor.step(state, True, fail)
        self.assertTrue(state['outage_notified'])
        monitor.step(state, True, messages.append)
        self.assertEqual(len(messages), 2)

    def test_brief_failure_and_initial_success_silent(self):
        state, messages = {}, []
        for result in [True, False, False, True]:
            monitor.step(state, result, messages.append)
        self.assertEqual(messages, [])


if __name__ == '__main__':
    unittest.main()
