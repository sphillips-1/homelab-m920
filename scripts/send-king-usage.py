"""Relay the King's Windows Codex allowance source to the M920 monitor."""
import argparse
import hmac
import json
from pathlib import Path
import runpy
import time
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--king-source', type=Path, default=Path.home() / 'Documents/ChatGPT/CYD/firmware/king_usage.py')
    parser.add_argument('--url', default='http://192.168.4.27:8091/codex-usage')
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--print-key', action='store_true', help='Print the derived key for private Actions secret provisioning')
    args = parser.parse_args()
    king = runpy.run_path(str(args.king_source))
    key = king['usage_key']()
    if args.print_key:
        print(key.hex())
        return
    while True:
        now = time.time()
        values = king['latest'](Path.home() / '.codex/sessions', now)
        body = json.dumps({'timestamp': int(now), 'values': values}, separators=(',', ':')).encode()
        request = Request(args.url, data=body, headers={
            'Content-Type': 'application/json', 'X-Usage-Signature': hmac.digest(key, body, 'sha256').hex()})
        try:
            with urlopen(request, timeout=5) as response:
                response.read()
        except OSError as error:
            if not args.watch:
                raise
            print(f'Usage relay failed: {type(error).__name__}', flush=True)
        if not args.watch:
            return
        time.sleep(20)


if __name__ == '__main__':
    main()
