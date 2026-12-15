"""CLI entry point for running the Simple Photo Frame web server."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from app.main import create_app
from app.network import build_portal_url, detect_lan_ip


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Simple Photo Frame web server")
    parser.add_argument(
        "--photos-dir",
        type=Path,
        default=Path("./photos"),
        help="Folder containing slideshow photos (default: ./photos)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("./data"),
        help="Folder for settings, titles, and thumbnail cache (default: ./data)",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Host interface to bind (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="HTTP port to listen on (default: 8000)",
    )
    parser.add_argument(
        "--public-host",
        default=None,
        help="Optional hostname/IP to use in QR codes and LAN URLs",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    photos_dir = args.photos_dir.resolve()
    data_dir = args.data_dir.resolve()
    lan_host = args.public_host.strip() if args.public_host else detect_lan_ip()
    portal_url = build_portal_url(port=args.port, public_host=args.public_host)

    app = create_app(
        photos_dir=photos_dir,
        data_dir=data_dir,
        port=args.port,
        public_host=args.public_host,
    )

    print("\nSimple Photo Frame is running:")
    print(f"  Frame (local) : http://localhost:{args.port}/")
    print(f"  Frame (Wi-Fi) : http://{lan_host}:{args.port}/")
    print(f"  Portal (Wi-Fi): {portal_url}")
    print(f"  Photos folder : {photos_dir}")
    print("  Tip: Press 'F' or double-click the frame to enter fullscreen.\n")

    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
