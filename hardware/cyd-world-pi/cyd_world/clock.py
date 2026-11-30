"""Expose epoch time only when the Pi operating system reports synchronization."""

import subprocess
from threading import Lock
import time


def system_synchronized():
    try:
        result = subprocess.run(
            ["timedatectl", "show", "--property=NTPSynchronized", "--value"],
            capture_output=True,
            check=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.stdout.strip() == "yes"


class WorldClock:
    def __init__(self, probe=system_synchronized, epoch_ns=time.time_ns):
        self.probe = probe
        self.epoch_ns = epoch_ns
        self.lock = Lock()
        self.valid_until = 0
        self.synchronized = False

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            if now >= self.valid_until:
                self.synchronized = self.probe()
                self.valid_until = now + 2
            timestamp = self.epoch_ns() // 1_000_000 if self.synchronized else None
        if timestamp is not None and timestamp < 0:
            timestamp = None
        return {
            "protocol_version": 1,
            "server_time_unix_ms": timestamp,
            "clock_synchronized": timestamp is not None,
        }
