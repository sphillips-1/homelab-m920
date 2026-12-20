"""Apply managed DNS records from the protected M920 Actions job."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/pihole-monitor"))
import local_dns
import monitor

BACKUPS = Path("/srv/homelab/backups/pihole")
ROLES = ("secondary", "primary")
SSH_USERS = {"primary": "admin", "secondary": "sean"}


def merge(config, current):
    hosts, aliases = config["hosts"], config["aliases"]
    names = set(hosts) | set(aliases) | set(config["retired"])
    desired = {"dns.hosts": [], "dns.cnameRecords": [], "misc.dnsmasq_lines": []}
    for row in current["dns.hosts"]:
        ip, *labels = row.split()
        keep = [label for label in labels if label.lower().rstrip(".") not in names]
        if len(keep) == len(labels):
            desired["dns.hosts"].append(row)
        elif keep:
            desired["dns.hosts"].append(" ".join([ip, *keep]))
    desired["dns.hosts"].extend(f"{ip} {name}" for name, ip in hosts.items())
    desired["dns.cnameRecords"] = [row for row in current["dns.cnameRecords"]
                                   if row.split(",")[0].lower().rstrip(".") not in names]
    desired["dns.cnameRecords"].extend(f"{name},{target}" for name, target in aliases.items())
    rules = [f"local=/{name}/" for name in sorted(set(hosts) | set(aliases))]
    managed = {f"local=/{name}/" for name in names}
    desired["misc.dnsmasq_lines"] = [row for row in current["misc.dnsmasq_lines"] if row not in managed] + rules
    # An existing equivalent record order does not justify a restart.
    return {key: current[key] if sorted(rows) == sorted(current[key]) else rows
            for key, rows in desired.items()}


def remote(role, ip, request):
    prefix = "PIHOLE_" + role.upper()
    password = os.environ[prefix + "_SUDO"]
    if not password or "\n" in password or "\r" in password:
        raise ValueError("missing or invalid sudo credential")
    with tempfile.TemporaryDirectory() as tmp:
        key = Path(tmp) / "identity"
        known = Path(tmp) / "known_hosts"
        key.write_text(os.environ[prefix + "_KEY"].strip() + "\n")
        key.chmod(0o600)
        known.write_text(os.environ["PIHOLE_KNOWN_HOSTS"].strip() + "\n")
        args = ["ssh", "-F", "/dev/null", "-T", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
                "-oStrictHostKeyChecking=yes", "-oGlobalKnownHostsFile=/dev/null",
                f"-oUserKnownHostsFile={known}", "-oConnectTimeout=8", "-i", str(key), f"{SSH_USERS[role]}@{ip}"]
        helper = (ROOT / "scripts/pihole-settings.py").read_text()
        # Separate sudo's input from the JSON even if the account has a cached ticket.
        command = ("IFS= read -r pw && printf '%s\\n' \"$pw\" | sudo -S -p '' -v && "
                   "unset pw && sudo -n python3 -I -c " + shlex.quote(helper))
        proc = subprocess.run(args + [command], input=password + "\n" + json.dumps(request),
                              capture_output=True, text=True, timeout=180, env={"PATH": os.environ["PATH"]})
        if proc.returncode:
            raise RuntimeError(f"{role} admin command failed, check trust, credentials and FTL")
        return json.loads(proc.stdout)


def verify(config, ip):
    for attempt in range(6):
        if attempt:
            time.sleep(3)
        errors = local_dns.check(config, ip)
        if not errors:
            return
    raise RuntimeError("; ".join(errors[:5]))


def deploy(config, backup_root=BACKUPS, plan=False):
    os.umask(0o077)
    before = {role: remote(role, config[role], {}) for role in ROLES}
    after = {role: merge(config, before[role]) for role in ROLES}
    for role in ROLES:
        if before[role] != after[role]:
            remote(role, config[role], {"before": before[role], "after": after[role], "validate_only": True})
            print(f"{role} requires a DNS update")
    if plan:
        print("Both admin connections and proposed settings checked. No writes requested.")
        return
    if before == after:
        for role in ROLES:
            verify(config, config[role])
        print("Verified both Pi-holes. No settings changed.")
        return
    backup = Path(tempfile.mkdtemp(dir=backup_root, prefix=time.strftime("%Y%m%d-%H%M%S-")))
    with (backup / "settings.json").open("x") as stream:
        json.dump({"commit": os.environ.get("GITHUB_SHA"), "config": config, "before": before}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    print(f"Saved both DNS snapshots to {backup}", flush=True)
    if not all(monitor.dns_healthy(config[r]) for r in ROLES):
        raise RuntimeError("both resolvers must answer before rollout")
    changed = []
    try:
        for role in ROLES:
            ip = config[role]
            if before[role] != after[role]:
                changed.append(role)
                remote(role, ip, {"before": before[role], "after": after[role]})
            verify(config, ip)
            print(f"Verified {role} ({ip})", flush=True)
    except Exception:
        for role in reversed(changed):
            ip = config[role]
            try:
                live = remote(role, ip, {})
                if live != before[role]:
                    remote(role, ip, {"before": after[role], "after": before[role]})
                if remote(role, ip, {}) != before[role] or not monitor.dns_healthy(ip):
                    raise RuntimeError("recovery check failed")
                print(f"Restored {role}")
            except Exception:
                print(f"::error::Check {role} manually. Snapshot in {backup}")
                break  # Preserve the working resolver if the other did not recover.
        raise


if __name__ == "__main__":
    config = local_dns.load()
    if (sys.argv[1:] in (["--apply"], ["--plan"]) and os.getenv("GITHUB_ACTIONS") == "true"
            and os.getenv("GITHUB_REF") == "refs/heads/main"):
        try:
            deploy(config, plan=sys.argv[1] == "--plan")
        except Exception as exc:
            print(f"::error::DNS deployment failed ({type(exc).__name__})")
            try:
                subprocess.run(["docker", "exec", "pihole-monitor", "python", "-B",
                                "/app/monitor.py", "--deployment-failed"], check=True, timeout=25)
            except Exception:
                print("::warning::DNS deployment notification failed")
            sys.exit(1)
    else:
        raise SystemExit("Apply requires the protected main workflow.")
