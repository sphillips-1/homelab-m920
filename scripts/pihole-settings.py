"""Pi-side transaction executed only by the infrastructure workflow."""
import json
import subprocess
import sys
import tomllib

FIELDS = ("dns.hosts", "dns.cnameRecords", "misc.dnsmasq_lines")


def read():
    with open("/etc/pihole/pihole.toml", "rb") as stream:
        config = tomllib.load(stream)
    settings = {}
    for key in FIELDS:
        group, name = key.split(".")
        settings[key] = config[group][name]
        if not isinstance(settings[key], list):
            raise ValueError("unexpected Pi-hole schema")
    return settings


def run(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)


def write(settings, test=False):
    for key in FIELDS:
        if test or settings[key] != read()[key]:
            run("pihole-FTL", "--config", *(["-t"] if test else []), key, json.dumps(settings[key]))
    if not test:
        run("pihole-FTL", "dnsmasq-test")
        run("systemctl", "restart", "pihole-FTL")
        if read() != settings:
            raise RuntimeError("settings did not persist")


def main():
    request = json.load(sys.stdin)
    original = read()
    if request:
        if original != request["before"]:
            raise RuntimeError("settings changed after snapshot")
        target = request["after"]
        write(target, test=True)
        if request.get("validate_only"):
            print(json.dumps(original))
            return
        try:
            write(target)
        except Exception:
            write(original)
            raise
    print(json.dumps(read()))


if __name__ == "__main__":
    main()
