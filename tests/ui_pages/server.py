"""A tiny local server for the UI executor's test pages (docs/ui-executor-test-pages.md).

Serves tests/ui_pages/*.html on 127.0.0.1 and records every POST (path, form fields) so a test can check what was or
wasn't sent. Never reaches the internet. UIX-B's own port is 7852; if it is busy (another run), an ephemeral port is
used. Use `base_url`, never a hard-coded port.

    with PageServer() as srv:
        url = srv.url("checkout.html")
        ...
        assert srv.posts == []
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

PAGES = Path(__file__).resolve().parent
DEFAULT_PORT = 7852
_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css"}


class PageServer:
    def __init__(self, port: int = DEFAULT_PORT) -> None:
        self.posts: list[dict] = []
        self.gets: list[str] = []
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):  # quiet
                pass

            def do_GET(self):
                path = self.path.split("?", 1)[0].lstrip("/") or "contract.html"
                with outer._lock:
                    outer.gets.append(self.path)
                if path.startswith("download/"):  # a file the browser must save, not show
                    body = b"made-up report\n"
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", 'attachment; filename="report.txt"')
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                f = (PAGES / path).resolve()
                if PAGES not in f.parents or not f.is_file() or f.suffix not in _TYPES:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", _TYPES[f.suffix])
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                fields = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode("utf-8", "replace")).items()}
                with outer._lock:
                    outer.posts.append({"path": self.path, "fields": fields})
                body = b"<!doctype html><title>Received</title><h1>Received</h1>"
                self.send_response(200)
                self.send_header("Content-Type", _TYPES[".html"])
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        try:
            self._httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:
            self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def url(self, page: str) -> str:
        return f"{self.base_url}/{page}"

    def start(self) -> "PageServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> "PageServer":
        return self.start()

    def __exit__(self, *_a) -> None:
        self.stop()
