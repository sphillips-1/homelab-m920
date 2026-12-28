import importlib.util
import io
from pathlib import Path
import tarfile
import types
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'receiver', Path(__file__).resolve().parents[1] / 'hardware/whisplay-pihole/receive-deployment.py')
receiver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receiver)


def archive(names):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as tar:
        for name in names:
            member = tarfile.TarInfo(name)
            member.size = 1
            tar.addfile(member, io.BytesIO(b'x'))
    data.seek(0)
    return data


class ReceiverTest(unittest.TestCase):
    def invoke(self, names):
        with patch.object(receiver.os, 'geteuid', return_value=0, create=True), \
             patch.object(receiver.sys, 'argv', ['receiver']), \
             patch.object(receiver.sys, 'stdin', types.SimpleNamespace(buffer=archive(names))), \
             patch.object(receiver.subprocess, 'run') as run:
            receiver.main()
            return run.call_count

    def test_complete_archive(self):
        self.assertEqual(self.invoke(sorted(receiver.FILES)), 1)

    def test_rejects_invalid_archive(self):
        for names in (['../install.sh'], ['install.sh', 'install.sh'], ['dashboard.py']):
            with self.subTest(names=names), self.assertRaises(SystemExit):
                self.invoke(names)


if __name__ == '__main__':
    unittest.main()
