"""Serve the static prototype on loopback. It does not proxy the gateway."""
from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def do_POST(self):
        self.send_error(405, "READ_ONLY")

    def do_PUT(self):
        self.send_error(405, "READ_ONLY")

    def do_DELETE(self):
        self.send_error(405, "READ_ONLY")

    def do_GET(self):
        folded = self.path.casefold()
        if "?" in self.path or ".." in self.path or "8765" in self.path or "vault" in folded:
            self.send_error(404, "NOT_AVAILABLE")
            return
        super().do_GET()


def serve(directory: Path, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    if host != "127.0.0.1":
        raise RuntimeError("LOOPBACK_ONLY")
    handler = partial(QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer((host, port), handler)
    return server
