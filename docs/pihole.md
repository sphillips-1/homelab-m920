# Local DNS on the two Pi-holes

Edit [the inventory](../config/pihole/dns.json) in a pull request. The same file drives the M920Q monitor and the Deploy workflow. Both resolvers serve the same records independently. Neither copies its whole configuration to the other.

## Change a name

- Put an IPv4 address in `hosts` or map an alias directly to a managed host in `aliases`. Use lowercase names under `home.arpa` or `shelfgoblin.dev` and addresses on 192.168.4.0/24.
- Each managed name gets a dnsmasq `local=/name/` rule. This keeps queries for that name and its descendants on the LAN, including AAAA and HTTPS lookups. Check for public descendants first. Never enter a wildcard or an entire public zone.
- To remove a name, move it to `retired` so both servers remove its A or CNAME entry and its matching local rule. Keep the tombstone until both servers have converged. Retirement can expose public answers again. Deleting a key alone relinquishes ownership without deleting existing settings.
- Leave public Cloudflare routes alone. Jellyfin uses `jellyfin.home.arpa`. Verify a matching certificate and HTTPS route before enabling any additional hostname.
- Run `python3 -B -m unittest discover -s tests -p 'test_pihole*.py'`. On the LAN, run `python3 -B services/pihole-monitor/local_dns.py` to check actual answers.

## Enroll the infrastructure environment

Only the protected main Deploy workflow runs the administration step on the M920 runner. Leave `PIHOLE_DNS_MODE` unset for read-only DNS checks without credentials. The separate five-minute monitor reports drift through the existing Discord webhook. Audit warnings do not block unrelated releases.

1. Confirm Pi-hole v6, Python 3.11+, SSH and sudo as `admin` on the primary and `sean` on the secondary. Confirm each ED25519 host key against its local console. Investigate any mismatch before proceeding. No shared known-hosts file is edited.
2. Set the GitHub `infrastructure` environment secret `PIHOLE_KNOWN_HOSTS` to the two verified OpenSSH host entries, one per IP. Store dedicated, noninteractive SSH private keys in `PIHOLE_PRIMARY_KEY` and `PIHOLE_SECONDARY_KEY`. Store the corresponding Linux sudo passwords in `PIHOLE_PRIMARY_SUDO` and `PIHOLE_SECONDARY_SUDO`. The primary is .75 and the secondary is .44. Keep credentials, web passwords and backups out of Git. These credentials allow administrator access. Restrict environment approvals and runner access accordingly.
3. Set the environment variable `PIHOLE_DNS_MODE` to `plan`. Run Deploy on main. This tests login and reads the three arrays on both systems. Pi-hole validates proposed changes with `--config -t`. No settings are written. If this fails, leave writes disabled.
4. After a successful plan, set the variable to `apply` and dispatch Deploy on main. The same reconciliation runs on subsequent main releases. Remove the variable to suspend writes. The M920 runner transports the admin operation over pinned SSH only within the Actions job.

## Recovery and monitoring

After preflight the job saves both original arrays of hosts and CNAME records plus custom dnsmasq lines in a private timestamped directory under `/srv/homelab/backups/pihole` on the M920Q. This snapshot covers DNS settings only. Unmanaged rows are preserved. Equal settings skip writes and restarts.

The job checks internet resolution on both Pis, applies the secondary first, checks DNS syntax and restarts FTL on changed hosts only. Each server must answer the managed A records correctly, return no public AAAA or HTTPS records, and resolve example.com before proceeding. The job refuses to overwrite changes since the snapshot. If verification fails it attempts restoration in reverse order. Recovery stops if a resolver cannot be restored safely so the other stays available. Review Actions logs and the saved snapshot after any failure or interrupted job. A loss of connectivity or power may require manual recovery. A DNS failure does not roll back the rest of the M920 release.

For a bad inventory change, revert the Git commit, explicitly retire any added names, and rerun Deploy. Keep snapshot directories private and prune old ones after verifying recovery. The [monitor](../services/pihole-monitor/README.md) checks live answers, not every setting. It cannot detect a retired name left behind, a redundant rule, or an alias replaced by an equivalent address.
