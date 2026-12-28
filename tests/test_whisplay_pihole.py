import importlib.util
import io
from pathlib import Path
import struct
import unittest
from unittest.mock import MagicMock, patch
import wave

spec = importlib.util.spec_from_file_location(
    'dashboard', Path(__file__).resolve().parents[1] / 'hardware/whisplay-pihole/dashboard.py')
dashboard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dashboard)


class DnsProbeTest(unittest.TestCase):
    def reply(self, flags=0x8180, answers=1, ident=42):
        return struct.pack('!6H', ident, flags, 1, answers, 0, 0)

    def probe(self, reply=None, error=None):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.recv.return_value = reply
        sock.recv.side_effect = error
        with patch.object(dashboard.socket, 'socket', return_value=sock), \
             patch.object(dashboard.secrets, 'randbelow', return_value=42):
            result = dashboard.dns_probe('127.0.0.1')
        sock.connect.assert_called_once_with(('127.0.0.1', 53))
        return result

    def test_valid_answer(self):
        self.assertIsNotNone(self.probe(self.reply()))

    def test_invalid_answers(self):
        for reply in (b'', self.reply(ident=43), self.reply(flags=0x8380),
                      self.reply(flags=0x8183), self.reply(answers=0)):
            with self.subTest(reply=reply):
                self.assertIsNone(self.probe(reply))

    def test_timeout(self):
        self.assertIsNone(self.probe(error=TimeoutError()))


class ReadinessTest(unittest.TestCase):
    def test_notifies_after_draw(self):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        with patch.dict(dashboard.os.environ, {'NOTIFY_SOCKET': '/run/notify'}), \
             patch.object(dashboard.socket, 'AF_UNIX', 1, create=True), \
             patch.object(dashboard.socket, 'socket', return_value=sock):
            dashboard.notify_ready()
        sock.connect.assert_called_once_with('/run/notify')
        sock.sendall.assert_called_once_with(b'READY=1\nSTATUS=First Whisplay frame drawn')

    def test_manual_run_needs_no_systemd(self):
        with patch.dict(dashboard.os.environ, {}, clear=True):
            dashboard.notify_ready()


class AudioTest(unittest.TestCase):
    def test_tone_is_short_stereo_wav(self):
        with wave.open(io.BytesIO(dashboard.test_tone()), 'rb') as wav:
            self.assertEqual(wav.getnchannels(), 2)
            self.assertEqual(wav.getframerate(), 48000)
            self.assertAlmostEqual(wav.getnframes() / 48000, 0.35, places=2)

    def test_unverified_mixer_never_plays(self):
        with patch.object(dashboard.subprocess, 'run', return_value=MagicMock(stdout=': values=80')) as run:
            self.assertEqual(dashboard.play_test_tone(), 'Speaker level unverified')
            self.assertEqual(run.call_count, 1)

    def test_missing_audio_is_nonfatal(self):
        with patch.object(dashboard.subprocess, 'run', side_effect=FileNotFoundError):
            self.assertEqual(dashboard.play_test_tone(), 'Audio unavailable')


if __name__ == '__main__':
    unittest.main()
