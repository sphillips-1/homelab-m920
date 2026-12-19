"""Shared desired state and live DNS checks. Standard library only."""
import ipaddress
import json
from pathlib import Path
import re
import secrets
import socket
import struct
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "dns.json" if (ROOT / "dns.json").exists() else ROOT.parent.parent / "config/pihole/dns.json"
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
TYPES = {"A": 1, "AAAA": 28, "HTTPS": 65}


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate DNS key")
    return dict(pairs)


def load(path=CONFIG):
    config = json.loads(path.read_text(), object_pairs_hook=unique)
    validate(config)
    return config


def validate(config):
    if set(config) != {"primary", "secondary", "hosts", "aliases", "retired"}:
        raise ValueError("unexpected DNS settings")
    hosts, aliases, retired = config["hosts"], config["aliases"], config["retired"]
    if not isinstance(hosts, dict) or not hosts or not isinstance(aliases, dict) or not isinstance(retired, list):
        raise ValueError("invalid record collections")
    names = [*hosts, *aliases, *retired]
    if len(set(names)) != len(names) or config["primary"] == config["secondary"]:
        raise ValueError("duplicate record or resolver")
    for name in names:
        if (len(name) > 253 or not name.endswith((".home.arpa", ".shelfgoblin.dev"))
                or not all(LABEL.fullmatch(part) for part in name.split("."))):
            raise ValueError(f"invalid local name {name!r}")
    if any(target not in hosts for target in aliases.values()):
        raise ValueError("alias must point directly to a managed host")
    for ip in [config["primary"], config["secondary"], *hosts.values()]:
        if not isinstance(ip, str) or ipaddress.IPv4Address(ip) not in ipaddress.IPv4Network("192.168.4.0/24").hosts():
            raise ValueError("expected a LAN address")


def query(server, name, kind):
    ident = secrets.randbelow(65536)
    question = b"".join(bytes([len(part)]) + part.encode() for part in name.split("."))
    question += struct.pack("!BHH", 0, TYPES[kind], 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        sock.connect((server, 53))
        sock.send(struct.pack("!6H", ident, 0x100, 1, 0, 0, 0) + question)
        reply = sock.recv(4096)
    rid, flags, count, answers, _, _ = struct.unpack_from("!6H", reply)
    if rid != ident or flags & 0xfa0f != 0x8000 or count != 1 or not reply[12:].startswith(question):
        raise ValueError("invalid or unsuccessful DNS response")
    pos = 12 + len(question)
    values = []
    for _ in range(answers):
        while 0 < reply[pos] < 64:
            pos += reply[pos] + 1
        if reply[pos] and reply[pos] < 192:
            raise ValueError("invalid DNS label")
        pos += 2 if reply[pos] else 1
        typ, cls, _, size = struct.unpack_from("!HHIH", reply, pos)
        pos += 10
        data = reply[pos:pos + size]
        if len(data) != size or cls != 1:
            raise ValueError("invalid answer")
        if typ == TYPES[kind]:
            values.append(socket.inet_ntoa(data) if kind == "A" else kind)
        elif typ != 5:
            raise ValueError("unexpected record type")
        pos += size
    return values


def check(config, server):
    records = dict(config["hosts"])
    records.update({name: records[target] for name, target in config["aliases"].items()})

    def inspect(job):
        name, kind = job
        try:
            got = query(server, name, kind)
            if name == "example.com":
                if got:
                    return
            elif got == ([records[name]] if kind == "A" else []):
                return
            return f"{server} {name} {kind} returned {got}"
        except (OSError, ValueError, IndexError, struct.error):
            return f"{server} {name} {kind} query failed"

    jobs = [(name, kind) for name in records for kind in TYPES] + [("example.com", "A")]
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(filter(None, pool.map(inspect, jobs)))


def audit(config):
    return [problem for role in ("secondary", "primary") for problem in check(config, config[role])]


if __name__ == "__main__":
    problems = audit(load())
    print("\n".join(problems) or "Both resolvers match the local DNS inventory.")
    raise SystemExit(bool(problems))
