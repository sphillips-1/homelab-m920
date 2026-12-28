#!/usr/bin/python3 -I
"""Root-only receiver for the Whisplay Actions deployment package."""
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

FILES = {'dashboard.py', 'install.sh', 'whisplay-pihole.service', 'whisplay.py', 'LICENSE'}


def main():
    if os.geteuid() != 0 or len(sys.argv) != 1:
        raise SystemExit('Run as root without arguments.')
    with tempfile.TemporaryDirectory(prefix='whisplay-deploy-') as directory:
        seen = set()
        with tarfile.open(fileobj=sys.stdin.buffer, mode='r|') as archive:
            for member in archive:
                if (member.name not in FILES or member.name in seen or not member.isfile()
                        or not 0 < member.size <= 2 * 1024 * 1024):
                    raise SystemExit('Invalid deployment archive.')
                seen.add(member.name)
                with archive.extractfile(member) as source:
                    (Path(directory) / member.name).write_bytes(source.read())
        if seen != FILES:
            raise SystemExit('Incomplete deployment archive.')
        subprocess.run(['/bin/bash', str(Path(directory) / 'install.sh')], check=True,
                       cwd=directory, env={'PATH': '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
                                           'HOME': '/root', 'LANG': 'C.UTF-8'})


if __name__ == '__main__':
    main()
