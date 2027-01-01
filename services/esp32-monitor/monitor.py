"""Read-only LAN metrics feed for the desk display; run as the SSH user."""
import json
import hmac
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from codex_usage import latest, live_limits


def cpu_times():
    values = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
    return sum(values), values[3] + values[4]


def collect(previous):
    current = cpu_times()
    total, idle = current[0] - previous[0], current[1] - previous[1]
    mem = {line.split(':')[0]: int(line.split()[1])
           for line in Path('/proc/meminfo').read_text().splitlines()}
    temperature = None
    for zone in sorted(Path('/sys/class/thermal').glob('thermal_zone*')):
        if zone.joinpath('type').read_text().strip() in ('x86_pkg_temp', 'cpu_thermal'):
            temperature = round(int(zone.joinpath('temp').read_text()) / 1000, 1)
            break
    containers = None
    try:
        output = subprocess.check_output(
            ['docker', 'ps', '-a', '--format', '{{json .}}'], timeout=4, text=True)
        rows = [json.loads(line) for line in output.splitlines()]
        containers = {'total': len(rows), 'running': sum(r['State'] == 'running' for r in rows),
                      'unhealthy': sum('(unhealthy)' in r['Status'] for r in rows)}
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    disks = {}
    for name, path in [('root', '/'), ('media', '/srv/homelab/storage')]:
        try:
            usage = shutil.disk_usage(path)
            disks[name] = round(100 * usage.used / usage.total, 1)
        except OSError:
            disks[name] = None
    return current, dict(cpu=round(100 * (1 - idle / total), 1) if total else 0,
                        ram=round(100 * (1 - mem['MemAvailable'] / mem['MemTotal']), 1),
                        temp=temperature, disks=disks, containers=containers,
                        uptime=int(float(Path('/proc/uptime').read_text().split()[0])),
                        sampled_at=int(time.time()))


snapshot = None
lock = threading.Lock()
usage_push = None
live_usage = None
key_file = Path('/srv/homelab/appdata/esp32-monitor/king-usage.key')


def usage_key():
    try:
        key = bytes.fromhex(key_file.read_text().strip())
        return key if len(key) == 32 else None
    except (OSError, ValueError):
        return None


def accept_usage(body, signature, key, now):
    if (not key or len(signature) != 64 or any(c not in '0123456789abcdef' for c in signature)
            or not hmac.compare_digest(hmac.digest(key, body, 'sha256').hex(), signature)):
        return None
    try:
        data = json.loads(body)
        stamp, values = data['timestamp'], data['values']
        if (type(stamp) is int and abs(now - stamp) <= 60 and isinstance(values, list)
                and len(values) == 2 and all(type(v) is int and -1 <= v <= 100 for v in values)):
            return stamp, values
    except (ValueError, KeyError, TypeError):
        pass
    return None


def poll_live_usage():
    global live_usage
    while True:
        values = live_limits()
        if values is not None and any(value >= 0 for value in values):
            with lock:
                live_usage = (time.monotonic(), values)
        time.sleep(45)


def sample():
    global snapshot
    previous = cpu_times()
    while True:
        time.sleep(5)
        try:
            previous, result = collect(previous)
            with lock:
                pushed = usage_push
                live = live_usage
            if live and 0 <= time.monotonic() - live[0] < 90:
                five_hour, weekly = live[1]
            elif pushed and 0 <= time.time() - pushed[0] < 90:
                five_hour, weekly = pushed[1]
            else:
                # Read only allowance fields. Never return session content.
                roots = [Path.home() / '.codex/sessions',
                         Path('/srv/homelab/appdata/codex-remote/home/.codex/sessions'),
                         Path('/srv/homelab/appdata/happy-coder/home/.codex/sessions')]
                five_hour, weekly = latest(roots, time.time())
            result['codex'] = {'five_hour': five_hour, 'weekly': weekly}
            with lock:
                snapshot = result
        except Exception as error:
            print(f'Sampling failed: {type(error).__name__}', flush=True)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        global usage_push
        if self.path != '/codex-usage':
            self.send_error(404)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            length = 0
        if not 0 < length <= 256:
            self.send_error(400)
            return
        body = self.rfile.read(length)
        result = accept_usage(body, self.headers.get('X-Usage-Signature', ''), usage_key(), time.time())
        if not result:
            self.send_error(403)
            return
        with lock:
            if usage_push and result[0] < usage_push[0]:
                self.send_error(409)
                return
            usage_push = result
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path != '/status':
            self.send_error(404)
            return
        with lock:
            result = snapshot
        fresh = result is not None and time.time() - result['sampled_at'] < 20
        body = json.dumps(result if fresh else {'error': 'metrics unavailable'}).encode()
        self.send_response(200 if fresh else 503)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    threading.Thread(target=poll_live_usage, daemon=True).start()
    threading.Thread(target=sample, daemon=True).start()
    ThreadingHTTPServer((os.environ.get('MONITOR_BIND', '192.168.4.27'), 8091), Handler).serve_forever()
