"""Read the same Codex allowance windows displayed by the King."""
from datetime import datetime
import json
from pathlib import Path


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
