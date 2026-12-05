"""The local API's launch token and Host check (T1).

At launch the Rust shell makes a random token and passes it to the backend
in OCULIZ_API_TOKEN (and to its webviews). Every /api/ request must carry it:
the X-Oculiz-Token header, or, for GET requests that can't send headers
(EventSource streams, <img>/<iframe> sources), a `token` query parameter.
Requests with another Host than 127.0.0.1:<port> / localhost:<port> are
refused (DNS rebinding). The static frontend stays open so the page loads;
the sign-in callbacks a system browser lands on are open too.

The token never reaches a log: it is removed from the request's query string
before anything else sees it, and a logging filter scrubs `token=` from every
record (access log, error log, the companion's own logs).

Running from source (run.sh / run.ps1 set OCULIZ_EXTERNAL_BACKEND=1): the
backend writes its token to the app's data folder (`api-token`, user-only) so
the app started with OCULIZ_EXTERNAL_BACKEND=1 can read it. A normal launch
never writes it.
"""

from __future__ import annotations

import hmac
import logging
import os
import re
import secrets
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

HEADER = "x-oculiz-token"
PARAM = "token"
DEFAULT_PORT = 7842
# Opened by the user's own browser (OAuth / checkout redirects): no token there.
OPEN_PATHS = re.compile(r"^/api/(auth/oauth/[^/]+/callback|pro/callback)$")
_SCRUB = re.compile(r"(?i)((?:[?&]|\b)token=)[^&\s\"']+")

_generated: str | None = None


def token() -> str:
    """This launch's token: the shell's, else one made here."""
    global _generated
    env = os.environ.get("OCULIZ_API_TOKEN", "").strip()
    if env:
        return env
    if _generated is None:
        _generated = secrets.token_urlsafe(32)
    return _generated


def source_mode() -> bool:
    return os.environ.get("OCULIZ_EXTERNAL_BACKEND") == "1"


def app_data_dir() -> Path:
    """The packaged app's data folder (Tauri's app_data_dir for com.oculiz.app)."""
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "com.oculiz.app"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "com.oculiz.app"
    return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "com.oculiz.app"


def token_file() -> Path:
    return Path(os.environ.get("OCULIZ_TOKEN_FILE") or app_data_dir() / "api-token")


def write_token_file() -> Path | None:
    """Source mode only: share the token with the app (user-only file)."""
    if not source_mode():
        return None
    path = token_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token())
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def allowed_hosts() -> set[str]:
    port = os.environ.get("OCULIZ_PORT", str(DEFAULT_PORT)).strip() or str(DEFAULT_PORT)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    hosts |= {h.strip() for h in os.environ.get("OCULIZ_ALLOWED_HOSTS", "").split(",") if h.strip()}
    return hosts


def scrub(text: str) -> str:
    return _SCRUB.sub(r"\1<redacted>", text or "")


def _scrub_arg(a):
    if isinstance(a, (int, float, bool)) or a is None:
        return a
    text = a if isinstance(a, str) else str(a)  # a URL object, bytes, ...
    return scrub(text) if "token=" in text.lower() else a


class ScrubTokens(logging.Filter):
    """Removes `token=...` from a log record, whatever logger it came from."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str) and "token=" in record.msg.lower():
                record.msg = scrub(record.msg)
            if record.args:
                args = record.args if isinstance(record.args, tuple) else (record.args,)
                record.args = tuple(_scrub_arg(a) for a in args)
        except Exception:
            pass
        return True


_FILTER = ScrubTokens()


def install_log_scrub() -> None:
    for name in ("", "uvicorn", "uvicorn.access", "uvicorn.error", "fastapi", "starlette", "httpx", "httpcore"):
        lg = logging.getLogger(name)
        if _FILTER not in lg.filters:
            lg.addFilter(_FILTER)
        for h in lg.handlers:
            if _FILTER not in h.filters:
                h.addFilter(_FILTER)


class ApiGuard:
    """ASGI middleware: Host check on everything, token on /api/."""

    def __init__(self, app) -> None:
        self.app = app
        self._scrub_installed = False

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        if not self._scrub_installed:
            self._scrub_installed = True
            install_log_scrub()  # uvicorn's handlers exist by now
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        query = scope.get("query_string", b"").decode("latin-1")
        given = headers.get(HEADER, "")
        if query and PARAM in query:
            pairs = parse_qsl(query, keep_blank_values=True)
            if scope.get("method", "GET") == "GET" and not given:
                given = next((v for k, v in pairs if k == PARAM), "")
            # The token never goes further: not to handlers, error pages or the access log.
            scope["query_string"] = urlencode([(k, v) for k, v in pairs if k != PARAM]).encode("latin-1")
        if headers.get("host", "") not in allowed_hosts():
            return await _refuse(scope, send, 400, "bad host")
        path = scope.get("path", "")
        if path.startswith("/api/") and not OPEN_PATHS.match(path):
            if not given or not hmac.compare_digest(given.encode(), token().encode()):
                return await _refuse(scope, send, 401, "missing or wrong token")
        return await self.app(scope, receive, send)


async def _refuse(scope, send, status: int, reason: str) -> None:
    if scope["type"] == "websocket":
        await send({"type": "websocket.close", "code": 4401 if status == 401 else 4400})
        return
    body = ('{"detail": "' + reason + '"}').encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


# -- T7: content security --------------------------------------------------------------
# The app's own pages (index, companion, overlay, quick panel), served from the
# frontend folder. Scripts only from these files: no inline script, no eval, no
# inline event handlers, no plugins, no <base>, never framed. style-src keeps
# 'unsafe-inline' (the UI sets style="" throughout); that is styles only, never
# scripts. connect-src: this backend and Tauri's IPC (ipc: on macOS,
# http://ipc.localhost on Windows).
PAGE_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:",
    "media-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self' ipc: http://ipc.localhost",
    "frame-src 'self'",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])

# HTML a model or a page wrote (a saved Library file, a site preview): a
# sandbox with an opaque origin (no allow-same-origin), so it can't call a Tauri
# command (the capabilities match the app's page URLs only), read the app's
# storage or reach the API as the app; no fetch, no form posts, no plugins; its
# own inline script and style, Google Fonts, and images from here only.
SANDBOX_CSP = "; ".join([
    "sandbox allow-scripts allow-forms",
    "default-src 'none'",
    "script-src 'unsafe-inline'",
    "style-src 'unsafe-inline' https://fonts.googleapis.com",
    "font-src https://fonts.gstatic.com data:",
    "img-src 'self' data: blob:",
    "media-src 'self' data: blob:",
    "connect-src 'none'",
    "form-action 'none'",
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'self'",
])


def is_page(path: str) -> bool:
    """One of the app's own pages (not the API)."""
    return not path.startswith("/api/") and (path == "/" or path.endswith(".html"))


def page_headers(path: str) -> dict[str, str]:
    if not is_page(path):
        return {}
    return {"Content-Security-Policy": PAGE_CSP, "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer"}


def sandbox_headers() -> dict[str, str]:
    """For model- or page-written HTML served by the API."""
    return {"Content-Security-Policy": SANDBOX_CSP, "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer"}
