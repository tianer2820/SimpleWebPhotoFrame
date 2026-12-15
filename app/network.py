"""Local Wi-Fi IP detection and SVG QR code generation."""

from __future__ import annotations

import io
import socket

import segno


def detect_lan_ip() -> str:
    """Return the primary local network IPv4 address for LAN access."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass

    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except OSError:
        pass

    return "127.0.0.1"


def build_portal_url(port: int, public_host: str | None = None) -> str:
    """Build the local Wi-Fi URL for the management portal."""
    host = public_host.strip() if public_host else detect_lan_ip()
    return f"http://{host}:{port}/portal"


def render_qr_svg(url: str) -> bytes:
    """Render a crisp SVG QR code for the given URL."""
    qr = segno.make(url, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=5, border=2, xmldecl=False)
    return buf.getvalue()
