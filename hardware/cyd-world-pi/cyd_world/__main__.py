"""Start the CYD world API or the camp display."""

import argparse
import ipaddress
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    api = commands.add_parser("api", help="Run the local world API")
    api.add_argument("--database", type=Path, default=os.environ.get("CYD_WORLD_DB", "var/world.sqlite3"))
    api.add_argument("--host", default="0.0.0.0")
    api.add_argument("--port", type=int, choices=range(1, 65536), default=8000, metavar="PORT")
    api.add_argument("--advertise-ip", type=ipaddress.IPv4Address)
    api.add_argument("--no-discovery", action="store_true")
    display = commands.add_parser("display", help="Show the display-only camp and expeditions")
    display.add_argument("--windowed", action="store_true")
    display.add_argument("--api-url", default=os.environ.get("CYD_WORLD_API_URL", "http://127.0.0.1:8000"))
    args = parser.parse_args()

    if args.command == "api":
        import uvicorn
        from .api import create_app

        address = str(args.advertise_ip) if args.advertise_ip else None
        app = create_app(
            args.database, port=args.port, advertise=not args.no_discovery, advertise_address=address
        )
        uvicorn.run(app, host=args.host, port=args.port)
    else:
        from .display import run

        run(windowed=args.windowed, api_url=args.api_url)


if __name__ == "__main__":
    main()
