"""Read the same Codex allowance windows displayed by the King."""
from datetime import datetime
import json
import os
from pathlib import Path
import select
import subprocess
import time


def live_remaining(result, now):
    """Convert app-server camelCase windows to the display's remaining values."""
    if not isinstance(result, dict):
        return None
    limits = (result.get('rateLimitsByLimitId') or {}).get('codex') or result.get('rateLimits')
    if not isinstance(limits, dict) or limits.get('limitId', 'codex') not in (None, 'codex'):
        return None
    return remaining({
        name: {'window_minutes': (limits.get(name) or {}).get('windowDurationMins'),
               'used_percent': (limits.get(name) or {}).get('usedPercent'),
               'resets_at': (limits.get(name) or {}).get('resetsAt')}
        for name in ('primary', 'secondary')
    }, now)


def live_limits():
    """Read allowance windows from the signed-in Codex Remote CLI."""
    requests = [
        {'id': 1, 'method': 'initialize', 'params': {
            'clientInfo': {'name': 'cyd-monitor', 'version': '1.0.0'}}},
        {'method': 'initialized'},
        {'id': 2, 'method': 'account/rateLimits/read', 'params': {}},
    ]
    process = None
    try:
        process = subprocess.Popen(
            ['docker', 'exec', '-i', 'codex-remote', 'codex', 'app-server'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 10
        pending = b''

        def send(request):
            process.stdin.write(json.dumps(request).encode() + b'\n')
            process.stdin.flush()

        send(requests[0])
        while time.monotonic() < deadline:
            ready, _, _ = select.select([process.stdout], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                break
            pending += chunk
            if len(pending) > 1024 * 1024:
                break
            lines = pending.split(b'\n')
            pending = lines.pop()
            for line in lines:
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if message.get('id') == 1:
                    if 'error' in message:
                        return None
                    send(requests[1])
                    send(requests[2])
                elif message.get('id') == 2:
                    return live_remaining(message.get('result'), time.time())
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        pass
    finally:
        if process is not None:
            if process.stdin:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            if process.stdout:
                process.stdout.close()
    return None


def remaining(limits, now):
    def window(name, minutes):
        item = limits.get(name) or {}
        used = item.get('used_percent')
        reset = item.get('resets_at')
        if (item.get('window_minutes') == minutes and type(used) in (int, float)
                and 0 <= used <= 100 and type(reset) in (int, float) and reset > now):
            return int(100 - used)
        return -1
    return window('primary', 300), window('secondary', 10080)


def latest(roots, now):
    files = []
    for root in roots:
        try:
            files.extend((p.stat().st_mtime, p) for p in Path(root).rglob('*.jsonl'))
        except OSError:
            continue
    best, limits = now - 7 * 86400, {}
    for modified, path in sorted(files, key=lambda entry: entry[0], reverse=True):
        if modified < now - 7 * 86400:
            continue
        try:
            with path.open('rb') as stream:
                pos = stream.seek(0, 2)
                carry = b''
                while pos:
                    size = min(pos, 65536)
                    pos -= size
                    stream.seek(pos)
                    lines = (stream.read(size) + carry).split(b'\n')
                    carry = lines.pop(0) if pos else b''
                    for line in reversed(lines):
                        if b'"token_count"' not in line or b'"rate_limits"' not in line:
                            continue
                        try:
                            event = json.loads(line)
                            payload = event['payload']
                            data = payload['rate_limits']
                            if (event['type'] != 'event_msg' or payload['type'] != 'token_count'
                                    or data.get('limit_id') != 'codex'):
                                continue
                            stamp = datetime.fromisoformat(event['timestamp']).timestamp()
                        except (ValueError, TypeError, KeyError, AttributeError):
                            continue
                        if stamp <= now and stamp > best:
                            best, limits = stamp, data
                        pos = 0
                        break
        except OSError:
            continue
    return remaining(limits, now)
