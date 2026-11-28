"""Prepare a reduced-feature build of the pinned mu-muu TamaPoke source."""

import argparse
from pathlib import Path
import subprocess

REVISION = "ef3ce4a9af1d4fc66f71c99e08ec0a4dc0b5eb0f"
ORIGIN = "https://github.com/mu-muu/TamaPoke.git"
HERE = Path(__file__).resolve().parent

REPLACEMENTS = ("wifisync", "phonesteps", "link", "mailbox", "photos")


def prepare(checkout):
    if not checkout.exists():
        subprocess.run(["git", "init", str(checkout)], check=True)
        subprocess.run(["git", "fetch", "--depth=1", ORIGIN, REVISION], cwd=checkout, check=True)
        subprocess.run(["git", "checkout", "--detach", REVISION], cwd=checkout, check=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
    if revision != REVISION:
        raise ValueError(f"Expected mu-muu TamaPoke revision {REVISION}")

    # Validate the full set before writing to avoid leaving a partial profile.
    changes = []
    for name in REPLACEMENTS:
        destination = checkout / f"{name}.cpp"
        replacement = (HERE / f"{name}.cpp").read_text(encoding="utf-8")
        upstream = subprocess.check_output(
            ["git", "show", f"HEAD:{name}.cpp"], cwd=checkout
        ).decode("utf-8").replace("\r\n", "\n")
        current = destination.read_text(encoding="utf-8")
        if current not in (upstream, replacement):
            raise ValueError(f"Refusing to overwrite local edits in {destination}")
        changes.append((destination, replacement))
    for destination, replacement in changes:
        destination.write_text(replacement, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--cat", action="store_true", help="apply the ESP32 Cat hardware port to a fresh checkout")
    parser.add_argument("--no-ota", action="store_true", help="omit the Cat Wi-Fi and OTA services for size measurement")
    args = parser.parse_args()
    if args.no_ota and not args.cat:
        parser.error("--no-ota requires --cat")
    checkout = args.checkout.resolve()
    prepare(checkout)
    if args.cat:
        from cat_board import configure
        configure(checkout, ota=not args.no_ota)
