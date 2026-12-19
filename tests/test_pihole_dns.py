import copy
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


deploy = module("deploy-pihole")
settings = module("pihole-settings")
dns = deploy.local_dns
EMPTY = {key: [] for key in settings.FIELDS}


class Inventory(unittest.TestCase):
    def test_config(self):
        cfg = dns.load()
        self.assertEqual(len({cfg["primary"], cfg["secondary"]}), 2)
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=dns.unique)
        for change in ({"primary": cfg["secondary"]}, {"aliases": {"bad.home.arpa": "missing"}},
                       {"hosts": {"x.home.arpa": "8.8.8.8"}}, {"retired": ["*.home.arpa"]},
                       {"retired": [next(iter(cfg["hosts"]))]}):
            with self.assertRaises(ValueError):
                dns.validate(dict(cfg, **change))

    def test_converges_without_removing_unmanaged_settings(self):
        cfg = dict(dns.load(), hosts={"test.home.arpa": "192.168.4.27"},
                   aliases={"alias.home.arpa": "test.home.arpa"}, retired=["old.home.arpa"])
        old = {"dns.hosts": ["192.168.4.14 test.home.arpa keep.home.arpa", "192.168.4.19 old.home.arpa"],
               "dns.cnameRecords": ["other.home.arpa,keep.home.arpa"],
               "misc.dnsmasq_lines": ["local=/old.home.arpa/", "local=/private/"]}
        new = deploy.merge(cfg, old)
        self.assertEqual(new["dns.hosts"], ["192.168.4.14 keep.home.arpa", "192.168.4.27 test.home.arpa"])
        self.assertIn("alias.home.arpa,test.home.arpa", new["dns.cnameRecords"])
        self.assertIn("other.home.arpa,keep.home.arpa", new["dns.cnameRecords"])
        self.assertEqual(new["misc.dnsmasq_lines"], ["local=/private/", "local=/alias.home.arpa/",
                                                     "local=/test.home.arpa/"])
        self.assertEqual(deploy.merge(cfg, new), new)

    def test_dns_parser(self):
        with patch.object(dns.socket, "socket") as factory:
            sock = factory.return_value.__enter__.return_value

            def reply(size):
                request = sock.send.call_args.args[0]
                return (request[:2] + struct.pack("!5H", 0x8180, 1, 1, 0, 0) + request[12:]
                        + struct.pack("!HHHIH", 0xc00c, 1, 1, 60, 4) + bytes([192, 168, 4, 27]))
            sock.recv.side_effect = reply
            self.assertEqual(dns.query("192.168.4.44", "kids.home.arpa", "A"), ["192.168.4.27"])
            sock.recv.side_effect = lambda n: reply(n)[:-1]
            with self.assertRaises(ValueError):
                dns.query("192.168.4.44", "kids.home.arpa", "A")

    def test_http3_leak_and_recovery(self):
        cfg = dict(dns.load(), hosts={"test.home.arpa": "192.168.4.27"}, aliases={})
        with patch.object(dns, "query", side_effect=lambda ip, n, k:
                          {"HTTPS": ["HTTPS"], "AAAA": [], "A": ["192.168.4.27"]}[k]):
            problems = dns.audit(cfg)
        self.assertEqual(len(problems), 2)
        state, sent = {}, []
        for result in ([], problems, problems, [], []):
            deploy.monitor.drift_step(state, result, sent.append)
        self.assertEqual(len(sent), 2)
        self.assertIn("HTTPS", sent[0])


class Transaction(unittest.TestCase):
    def setUp(self):
        self.cfg = dns.load()
        self.live = {role: copy.deepcopy(EMPTY) for role in deploy.ROLES}
        self.events = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for p in (patch.object(deploy, "remote", side_effect=self.remote),
                  patch.object(deploy.monitor, "dns_healthy", return_value=True),
                  patch.object(deploy, "verify", side_effect=self.verify)):
            p.start()
            self.addCleanup(p.stop)

    def remote(self, role, ip, req):
        if req.get("validate_only"):
            return self.live[role]
        if req:
            backup = next(self.root.glob("*/settings.json"))
            self.assertEqual(set(json.loads(backup.read_text())["before"]), set(deploy.ROLES))
            self.assertEqual(req["before"], self.live[role])
            self.events.append(role)
            self.live[role] = req["after"]
        return self.live[role]

    def verify(self, cfg, ip):
        self.events.append(ip)

    def test_plan(self):
        deploy.deploy(self.cfg, self.root, plan=True)
        self.assertEqual(self.events, [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_order_and_noop(self):
        deploy.deploy(self.cfg, self.root)
        self.assertEqual(self.events, ["secondary", self.cfg["secondary"], "primary", self.cfg["primary"]])
        self.events.clear()
        deploy.deploy(self.cfg, self.root)
        self.assertEqual(self.events, [self.cfg["secondary"], self.cfg["primary"]])

    def test_missing_access_no_writes(self):
        deploy.remote.side_effect = [EMPTY, RuntimeError()]
        with self.assertRaises(RuntimeError):
            deploy.deploy(self.cfg, self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_rollback(self):
        for failure, expected in ((1, ["secondary", "secondary"]),
                                  (2, ["secondary", "primary", "primary", "secondary"])):
            self.events.clear()
            deploy.verify.side_effect = [None] * (failure - 1) + [RuntimeError()]
            with self.assertRaises(RuntimeError):
                deploy.deploy(self.cfg, self.root)
            self.assertEqual(self.events, expected)
            self.assertEqual(self.live, dict.fromkeys(deploy.ROLES, EMPTY))

    def test_partial_write_restores_snapshot(self):
        req = {"before": EMPTY, "after": deploy.merge(self.cfg, EMPTY)}
        with patch.object(settings, "read", return_value=EMPTY), patch.object(settings.json, "load", return_value=req), \
                patch.object(settings, "write", side_effect=[None, RuntimeError(), None]) as write:
            with self.assertRaises(RuntimeError):
                settings.main()
            write.assert_called_with(EMPTY)


if __name__ == "__main__":
    unittest.main()
