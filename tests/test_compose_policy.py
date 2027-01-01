"""Check fully resolved, tracked Compose models against homelab boundaries."""
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Existing private-access host ports. Any new publication requires review here.
PORTS = {"codex-remote": (42146, 42146), "audiobookshelf-gateway": (13378, 80), "authentik-server": (9000, 9000),
         "cyd-download": (8784, 8784), "calibre-web": (8083, 8083), "jellyfin": (8096, 8096), "beszel": (8090, 8090),
         "kids": (8092, 8080), "lan-proxy": (80, 8080), "local-ai-ollama": (11434, 11434),
         "local-ai-webui": (3000, 8080), "jackett": (9117, 9117), "prowlarr": (9696, 9696),
         "holyarrs-holyarrs-1": (6262, 6262)}


class ComposePolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files = subprocess.check_output(
            ["git", "ls-files", "services/*/compose.yml"], cwd=ROOT, text=True).splitlines()
        cls.models = {}
        for file in files:
            cls.models[file] = json.loads(subprocess.check_output(
                ["docker", "compose", "-f", file, "--profile", "*", "config", "--format", "json"],
                cwd=ROOT, text=True))

    def test_storage_and_network_boundaries(self):
        for file, model in self.models.items():
            for service in model["services"].values():
                name = service["container_name"]
                with self.subTest(service=name):
                    self.assertFalse(service.get("privileged", False))
                    self.assertNotIn(service.get("pid"), ("host",))
                    if service.get("network_mode") == "host":
                        self.assertEqual(name, "beszel-agent")
                    expected = [PORTS[name]] if name in PORTS else []
                    actual = [(int(p["published"]), int(p["target"])) for p in service.get("ports", [])]
                    self.assertEqual(actual, expected)
                    for port in service.get("ports", []):
                        if name in ("local-ai-ollama", "local-ai-webui", "jackett", "prowlarr"):
                            self.assertEqual(port.get("host_ip"), "127.0.0.1")
                        if name == "codex-remote":
                            self.assertEqual(port["protocol"], "udp")
                            self.assertEqual(port["host_ip"], "192.168.4.27")
                        else:
                            self.assertEqual(port.get("protocol", "tcp"), "tcp")
                        if name in ("cyd-download", "holyarrs-holyarrs-1", "holyarrs-qbittorrent-video-1"):
                            self.assertEqual(port.get("host_ip"), "192.168.4.27")
                        if name in ("jellyfin", "kids", "lan-proxy"):
                            self.assertNotIn(port.get("host_ip", ""), ("", "0.0.0.0", "::"))
                    for volume in service.get("volumes", []):
                        self.assertEqual(volume["type"], "bind", "Persistent volumes must have explicit host paths")
                        source = Path(volume["source"])
                        if source == Path("/var/run/docker.sock"):
                            self.assertEqual(name, "beszel-agent")
                            self.assertTrue(volume.get("read_only"))
                        elif source.is_relative_to(ROOT):
                            self.assertTrue(volume.get("read_only"), "Repository mounts must be read-only")
                            self.assertTrue(source.exists(), f"Missing repository mount: {source}")
                        else:
                            self.assertTrue(source.is_relative_to("/srv/homelab"), str(source))
                        if name == "jellyfin" and volume["target"].startswith("/media/"):
                            self.assertTrue(volume.get("read_only"), "Jellyfin media must remain read-only")

    def test_prowlarr_private_indexer_service(self):
        model = self.models["services/prowlarr/compose.yml"]
        service = model["services"]["prowlarr"]
        self.assertEqual(set(service["networks"]), {"homelab"})
        self.assertTrue(model["networks"]["homelab"]["external"])
        self.assertEqual(len(service["volumes"]), 1)
        self.assertEqual(service["volumes"][0]["source"], "/srv/homelab/appdata/prowlarr")
        self.assertEqual(service["volumes"][0]["target"], "/config")
        self.assertIn("healthcheck", service)

    def test_video_torrent_gateway_is_private(self):
        services = self.models["services/holyarrs/compose.yml"]["services"]
        self.assertFalse(services["qbittorrent-video"].get("ports"))
        gateway = services["video-gateway"]
        self.assertFalse(gateway.get("ports"))
        self.assertEqual(gateway["network_mode"], "service:qbittorrent-video")
        config = (ROOT / "services/holyarrs/video-gateway.conf").read_text()
        self.assertIn("auth_request /outpost.goauthentik.io/auth/nginx", config)

    def test_monitoring_agent_profile(self):
        model = self.models["services/monitoring/compose.yml"]
        agent = model["services"]["beszel-agent"]
        self.assertEqual(agent["profiles"], ["agent"])
        self.assertEqual(agent["environment"]["LISTEN"], "/beszel_socket/beszel.sock")
        self.assertEqual(agent["depends_on"]["beszel"]["condition"], "service_healthy")
        mounts = {v["target"]: v["source"] for v in agent["volumes"]}
        hub_mounts = {v["target"]: v["source"] for v in model["services"]["beszel"]["volumes"]}
        self.assertEqual(mounts["/beszel_socket"], hub_mounts["/beszel_socket"])

    def test_local_ai_resource_budget(self):
        services = self.models["services/local-ai/compose.yml"]["services"]
        self.assertEqual(sum(int(s["mem_limit"]) for s in services.values()), 8 * 1024**3)
        for service in services.values():
            self.assertEqual(service["memswap_limit"], service["mem_limit"])
            self.assertLessEqual(float(service["cpus"]), 3)
            self.assertLessEqual(service["cpu_shares"], 256)
        webui = services["open-webui"]["environment"]
        self.assertFalse(json.loads(webui["DEFAULT_MODEL_METADATA"])["capabilities"]["builtin_tools"])
        self.assertEqual(webui["ENABLE_PASSWORD_AUTH"], "false")
        self.assertEqual(webui["ENABLE_LOGIN_FORM"], "false")
        self.assertEqual(webui["OAUTH_AUTO_REDIRECT"], "true")
        self.assertEqual(webui["WEBUI_SECRET_KEY_FILE"], "/app/backend/data/.webui_secret_key")
        self.assertEqual(webui["ENABLE_SIGNUP"], "false")
        self.assertEqual(webui["ENABLE_INITIAL_ADMIN_SIGNUP"], "false")
        self.assertEqual(webui["OPENID_REDIRECT_URI"], "https://ai.shelfgoblin.dev/oauth/oidc/callback")
        env = services["ollama"]["environment"]
        self.assertEqual(env["OLLAMA_MAX_LOADED_MODELS"], "1")
        self.assertEqual(env["OLLAMA_NUM_PARALLEL"], "1")
        self.assertEqual(env["OLLAMA_CONTEXT_LENGTH"], "4096")


if __name__ == "__main__":
    unittest.main(verbosity=2)
