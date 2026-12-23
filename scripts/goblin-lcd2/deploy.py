"""Private M920 build and authenticated application-only OTA for Goblin LCD-2."""
import argparse
import contextlib
import hashlib
import hmac
import importlib.util
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time

PETS = {"ant": 1, "cat": 2}
PRIVATE_FILES = {
    "camp_backdrop.rgb565", "dungeon_backdrop.rgb565", "goblin_camp.bin",
    "kaykit_camp.rgb565", "include/camp_tiny_rpg_art.h", "include/camp_walkers.h",
    "include/scout_attacks.inc", "include/anim1_hurt.inc", "include/anim4_data.inc",
}
PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def private_ip(value):
    ip = ipaddress.IPv4Address(value)
    require(any(ip in net for net in PRIVATE_NETS), "Use a private LAN address")
    return str(ip)


def checked_asset(root, name, expected):
    path = root / name
    require(path.resolve().is_relative_to(root.resolve()) and path.is_file(), "Invalid private input path")
    require(not any(p.is_symlink() for p in (path, *path.parents) if p != root.parent), "Symlinked private input refused")
    require(re.fullmatch(r"[a-f0-9]{64}", expected or "") and digest(path) == expected,
            "Private input digest mismatch")
    return path


def stage_assets(source, inputs):
    manifest = json.loads((inputs / "manifest.json").read_text())
    require(set(manifest) == {"firmware", "card"} and set(manifest["firmware"]) == PRIVATE_FILES,
            "Private firmware manifest must contain the explicit LCD-2 asset set")
    for name, sha in manifest["firmware"].items():
        src = checked_asset(inputs / "firmware", name, sha)
        dest = source / "firmware/cyd" / name
        require(not dest.exists(), "Refusing to overwrite source with private input")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    card = inputs / "GoblinCamp"
    actual = {p.relative_to(card).as_posix() for p in card.rglob("*") if p.is_file()}
    require(actual == set(manifest["card"]), "Private card manifest inventory mismatch")
    for name, sha in manifest["card"].items():
        checked_asset(card, name, sha)
    return card


def build(source, inputs):
    card = stage_assets(source, inputs)
    venv = source.parent / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    python = venv / "bin/python"
    subprocess.run([str(python), "-m", "pip", "install", "platformio==6.1.19"], check=True)
    env = dict(os.environ)
    env.pop("PLATFORMIO_BUILD_DIR", None)
    subprocess.run([str(python), "-m", "platformio", "run", "-d", "firmware/cyd", "-e", "camp-s3-ant", "-e", "camp-s3-cat"], cwd=source, env=env, check=True)
    subprocess.run([str(python), "tests/check_local_release.py", str(card)], cwd=source, check=True)
    subprocess.run([str(python), "-m", "unittest", "discover", "-s", "tests", "-p", "test_lcd_console.py"], cwd=source, check=True)
    subprocess.run(["node", "tests/lcd_console_test.cjs"], cwd=source, check=True)
    for pet in PETS:
        verify_image(image_path(source, pet), pet)


def image_path(source, pet):
    require(pet in PETS, "Unsupported device")
    return source / "firmware/cyd/.pio/build" / f"camp-s3-{pet}" / "firmware.bin"


def verify_image(path, pet):
    data = path.read_bytes()
    other = "cat" if pet == "ant" else "ant"
    require(32 < len(data) <= 0x1E0000 and data[0] == 0xE9, "Invalid LCD-2 OTA image size/header")
    require(data[23] == 1 and hashlib.sha256(data[:-32]).digest() == data[-32:], "Invalid image digest")
    require(f"Goblin-{pet.title()}".encode() + b"\0" in data and f"Goblin-{other.title()}".encode() + b"\0" not in data,
            "Image hostname mismatch")
    require(f"tribe-{pet}".encode() + b"\0" in data and f"tribe-{other}".encode() + b"\0" not in data,
            "Image save namespace mismatch")
    return digest(path)


def load_console(source):
    sys.path.insert(0, str(source / "firmware/cyd"))
    import lcd_console
    return lcd_console


def targets():
    result = {}
    for pet, seat in PETS.items():
        prefix = f"GOBLIN_{pet.upper()}_"
        ip = private_ip(os.environ[prefix + "IP"])
        mac = os.environ[prefix + "MAC"].lower()
        key = os.environ[prefix + "OTA_KEY"]
        require(re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac), "Invalid expected MAC")
        require(re.fullmatch(r"[0-9a-f]{64}", key), "Invalid device OTA key")
        result[pet] = dict(ip=ip, mac=mac, key=key, seat=seat)
    require(all(result["ant"][k] != result["cat"][k] for k in ("ip", "mac", "key")), "Device IPs, MACs and keys must be distinct")
    return result


def command_json(*args):
    return json.loads(subprocess.check_output(args, stderr=subprocess.DEVNULL))


def status(console, target):
    key = hmac.digest(target["key"].encode(), b"Goblin-LCD-admin-v1", "sha256")
    result = console.command(target["ip"], target["seat"], key, {"action": "status", "slot": 0})
    require(result.get("ok") is True and result.get("seat") == target["seat"], "Signed device seat mismatch")
    require(result.get("saveOK") == 1 and result.get("ota") == 1, "Device save or OTA not healthy")
    # Authenticate the device before examining its populated kernel neighbor entry.
    route = command_json("ip", "-j", "route", "get", target["ip"])[0]
    require(not route.get("gateway") and route.get("dev") and route.get("prefsrc"), "LCD-2 must be directly reachable over LAN")
    neighbor = command_json("ip", "-j", "neigh", "show", "to", target["ip"], "dev", route["dev"])
    def usable(n):
        states = n.get("state", [])
        if isinstance(states, str):
            states = [states]
        return n.get("lladdr", "").lower() == target["mac"] and not set(states) & {"FAILED", "INCOMPLETE"}
    require(any(usable(n) for n in neighbor), "LAN MAC mismatch")
    return result, route["prefsrc"]


def idle(info):
    require(info.get("phase") == 0 and info.get("captives") == 0 and info.get("danger", 99) <= 1,
            "Wait until both goblins are home and no rescue is active")
    require(info.get("artPending") == 0 and info.get("uptimeMs", 0) >= 120000,
            "Wait for stable boot and no pending art activation")


def check_reboot(before, after):
    require(0 <= after.get("uptimeMs", -1) < min(before["uptimeMs"], 120000), "New boot not observed")
    for field in ("tribe", "card", "artRunning", "artSelected", "animationLoaded"):
        require(before.get(field) == after.get(field), "Post-update saved tribe/art status differs")
    require(after.get("artPending") == 0, "Pending artwork after update")


def upload(source, pet, target, local_ip, private_root):
    # Pass the key in-process, never in argv or public Actions logs.
    path = Path(os.environ["PLATFORMIO_CORE_DIR"]) / "packages/framework-arduinoespressif32/tools/espota.py"
    spec = importlib.util.spec_from_file_location("goblin_espota", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # espota.main normally initializes this global from CLI arguments.
    module.TIMEOUT = 10
    with socket.socket() as sock:
        sock.bind((local_ip, 0))
        port = sock.getsockname()[1]
    log = private_root / f"ota-{pet}-{time.time_ns()}.log"
    with log.open("x") as stream, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
        logging.disable(logging.CRITICAL)
        try:
            code = module.serve(target["ip"], local_ip, 3232, port, target["key"], str(image_path(source, pet)))
        except SystemExit as exc:
            code = exc.code
        finally:
            logging.disable(logging.NOTSET)
    require(code == 0, f"{pet} OTA failed; inspect private runner log")


def deploy(source, private_root):
    require(os.environ.get("GOBLIN_LCD2_GATE_CONFIGURED") == "yes", "Approval gate not configured")
    console = load_console(source)
    devices = targets()
    hashes = {pet: verify_image(image_path(source, pet), pet) for pet in PETS}
    record = {"source_sha": os.environ["SOURCE_SHA"], "images": hashes, "devices": {}, "status": "preflight"}
    receipt = private_root / f"deployment-{time.time_ns()}.json"
    def persist():
        receipt.write_text(json.dumps(record, indent=2) + "\n")
    persist()
    # A failure on either board before any upload leaves both untouched.
    for pet, target in devices.items():
        before, _ = status(console, target)
        idle(before)
    record["status"] = "deploying"
    persist()
    for pet, target in devices.items():
        try:
            before, local_ip = status(console, target)
            idle(before)
            record["devices"][pet] = {"status": "uploading", "before": before}
            persist()
            upload(source, pet, target, local_ip, private_root)
            record["devices"][pet]["status"] = "upload accepted"
            persist()
            deadline = time.monotonic() + 120
            while True:
                time.sleep(4)
                try:
                    after, _ = status(console, target)
                    check_reboot(before, after)
                    break
                except (OSError, RuntimeError, ValueError):
                    if time.monotonic() >= deadline:
                        raise RuntimeError(f"{pet} did not pass signed post-reboot checks") from None
            record["devices"][pet].update(status="verified reboot", after=after)
            persist()
            print(f"{pet}: authenticated upload and signed post-reboot checks passed", flush=True)
        except BaseException:
            record["status"] = "failed/possibly partial; inspect private receipt"
            persist()
            raise
    record["status"] = "both verified reboot"
    persist()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("build", "report", "deploy"))
    p.add_argument("source", type=Path)
    p.add_argument("private", type=Path, nargs="?")
    a = p.parse_args()
    try:
        if a.mode == "build":
            build(a.source, a.private)
        elif a.mode == "report":
            for pet in PETS:
                path = image_path(a.source, pet)
                verify_image(path, pet)
                print(f"{pet}: {path.stat().st_size} bytes, verified OTA image")
        else:
            deploy(a.source, a.private)
    except Exception as exc:
        # Build diagnostics are already redirected privately; avoid exposing IPs,
        # secret values or private paths from third-party errors in Actions logs.
        print(f"LCD-2 {a.mode} failed ({type(exc).__name__}); inspect private runner records.", file=sys.stderr)
        if a.mode == "build":
            raise
        sys.exit(1)


if __name__ == "__main__":
    main()
