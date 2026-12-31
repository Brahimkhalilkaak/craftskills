r"""Serve any project's sop/animation folder using the assembly-sop Three.js viewer.

Mounts:
  - `/`      -> <assembly-sop>/viewer/    (reusable index.html, step-player.js, ui.js, Three.js vendor)
  - `/sop/`  -> <project>/sop/animation/  (project-specific sop.json and models/*.glb)

Usage:
  python serve_sop.py <path/to/project/sop/animation> [--port 8088] [--no-open]
"""

from __future__ import annotations

import argparse
import http.server
import posixpath
import socketserver
import urllib.parse
import webbrowser
from pathlib import Path

VIEWER_DIR = Path(__file__).resolve().parents[1] / "viewer"


class DualRootSopHandler(http.server.SimpleHTTPRequestHandler):
    sop_dir: Path = Path(".")
    viewer_dir: Path = VIEWER_DIR

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".ts": "text/typescript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".glb": "model/gltf-binary",
        ".gltf": "model/gltf+json",
        ".json": "application/json; charset=utf-8",
    }

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def translate_path(self, path: str) -> str:
        parsed = urllib.parse.urlsplit(path).path
        clean = posixpath.normpath(urllib.parse.unquote(parsed))
        if clean == "/sop" or clean.startswith("/sop/"):
            rel = clean[5:] if clean.startswith("/sop/") else ""
            base = self.sop_dir.resolve()
        else:
            rel = clean.lstrip("/")
            base = self.viewer_dir.resolve()
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return str(base / "__forbidden__")
        return str(target)


class ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


def main():
    parser = argparse.ArgumentParser(description="Serve a project's sop/animation folder via assembly-sop viewer")
    parser.add_argument("sop_dir", type=Path, help="Path to <project>/sop/animation directory containing sop.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--no-open", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    sop_root = args.sop_dir.resolve()
    if not (sop_root / "sop.json").exists():
        raise SystemExit(f"Error: {sop_root / 'sop.json'} not found.")

    class BoundHandler(DualRootSopHandler):
        sop_dir = sop_root
        viewer_dir = VIEWER_DIR

    url = f"http://{args.host}:{args.port}/"
    with ReusableTCPServer((args.host, args.port), BoundHandler) as httpd:
        print(f"Serving Assembly SOP at {url}")
        print(f"  Viewer : {VIEWER_DIR}")
        print(f"  SOP Dir: {sop_root}")
        print("Press Ctrl+C to stop.")
        if not args.no_open:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.")


if __name__ == "__main__":
    main()
