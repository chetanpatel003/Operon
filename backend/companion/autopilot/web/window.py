"""Oculiz's own browser window for the web lane (UIX-B): Chromium, driven by Playwright, with a persistent profile.

- ALWAYS Oculiz's own Chromium and its own profile folder, <data dir>/web-profile (sign-ins stay there; the user's
  Chrome and its profile are never touched). A profile path anywhere else is refused (ProfilePathError).
- The product window is visible (headless=False). Headless exists for tests only: it is an argument nothing in the
  product passes.
- Playwright is imported here, lazily, when a window is opened. Importing this module costs nothing and works
  without Playwright installed.
- The window follows popups and new tabs (the newest page is the active one), dismisses JS dialogs and reports them,
  cancels every download and every file chooser and REPORTS them (events) instead of doing them silently.
- The user's activity (a trusted mouse move, key, wheel or click in the page) is the pause signal; Esc and the bar's
  Stop are the stop signal (bar_js.py). The driver's own input is not counted (see driving()).
- For tests, `allow_hosts` blocks every other host in the whole context (first page, popups and new tabs), at the
  network layer (a route) and at the resolver (a Chromium flag). The product passes None: no block.
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import time
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import urlparse

from .... import paths
from .bar_js import BAR_JS
from .install import configure_env

IDLE_RELEASE_S = 2.0  # the user has "let go" when they haven't touched the window for this long
INPUT_ECHO_S = 0.3  # our own input comes back from the page a moment later: ignore it for this long


class ProfilePathError(ValueError):
    """A profile folder outside <data dir>/web-profile."""


class BrowserMissing(RuntimeError):
    """Playwright or its Chromium isn't installed (see install.ensure_browser)."""


def profile_root() -> Path:
    return paths.data_dir() / "web-profile"


def check_profile_path(path) -> Path:
    """The profile folder, resolved (symlinks and ..), or ProfilePathError when it isn't inside web-profile."""
    root = profile_root().resolve()
    p = Path(path).expanduser().resolve()
    if p != root and root not in p.parents:
        raise ProfilePathError("The web window's profile must live inside Oculiz's own web-profile folder.")
    return p


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


class Window:
    def __init__(self, *, profile_dir=None, headless: bool = False, allow_hosts: Optional[Iterable[str]] = None,
                 clock: Callable[[], float] = time.monotonic, viewport: Optional[dict] = None) -> None:
        self.profile = check_profile_path(profile_dir if profile_dir is not None else profile_root() / "default")
        self.headless = headless
        self.allow_hosts = None if allow_hosts is None else frozenset(h.lower() for h in allow_hosts)
        self.viewport = viewport
        self._now = clock
        self._token = secrets.token_hex(12)
        self._name = "__oculiz_" + secrets.token_hex(6)
        self._pw = None
        self.context = None
        self.pages: list = []
        self.active = None
        self.closed = False
        self.events: list[dict] = []  # {"kind": "download"|"upload"|"popup"|"dialog", ...}
        self.blocked: list[str] = []  # hosts the test network block refused
        self.domains: list[str] = []  # hosts of top-level pages, in the order first seen
        self.stop = False
        self._sticky = False
        self._last_user: Optional[float] = None
        self._driving = 0
        self._ignore_until = 0.0

    # -- launch / close -------------------------------------------------------------------------------------
    async def open(self) -> "Window":
        try:
            from playwright.async_api import async_playwright
        except ImportError as e:
            raise BrowserMissing("Playwright isn't installed.") from e
        self.profile.mkdir(parents=True, exist_ok=True)
        configure_env()
        self._pw = await async_playwright().start()
        args = []
        kw: dict = dict(user_data_dir=str(self.profile), headless=self.headless, accept_downloads=False,
                        ignore_default_args=["--enable-automation"])
        if self.viewport:
            kw["viewport"] = self.viewport
        else:
            kw["no_viewport"] = True  # the real window size: the user can resize it
        if self.allow_hosts is not None:
            kw["service_workers"] = "block"
            rules = ", ".join(["MAP * ~NOTFOUND"] + [f"EXCLUDE {h}" for h in sorted(self.allow_hosts)])
            args.append(f"--host-resolver-rules={rules}")
        kw["args"] = args
        try:
            self.context = await self._pw.chromium.launch_persistent_context(**kw)
        except Exception as e:
            await self._stop_pw()
            raise BrowserMissing(f"Oculiz's browser couldn't start: {type(e).__name__}") from e
        ctx = self.context
        await ctx.expose_binding(self._name, self._on_signal)
        await ctx.add_init_script(BAR_JS.replace("__NAME__", self._name).replace("__TOKEN__", self._token))
        if self.allow_hosts is not None:
            await ctx.route("**/*", self._route)
        ctx.on("page", self._adopt)
        ctx.on("close", lambda *_: self._mark_closed())
        for p in list(ctx.pages):
            self._adopt(p, popup=False)
        if not self.pages:
            self._adopt(await ctx.new_page(), popup=False)
        return self

    async def close(self) -> None:
        if self.closed and self.context is None and self._pw is None:
            return
        self.closed = True
        ctx, self.context = self.context, None
        if ctx is not None:
            with contextlib.suppress(Exception):
                await ctx.close()
        await self._stop_pw()
        self.pages, self.active = [], None

    async def _stop_pw(self) -> None:
        pw, self._pw = self._pw, None
        if pw is not None:
            with contextlib.suppress(Exception):
                await pw.stop()

    def _mark_closed(self) -> None:
        self.closed = True

    # -- pages ----------------------------------------------------------------------------------------------
    def _adopt(self, page, popup: bool = True) -> None:
        self.pages.append(page)
        self.active = page
        if popup:
            self.events.append({"kind": "popup", "host": _host(page.url)})
        page.on("close", lambda *_: self._page_closed(page))
        page.on("download", lambda d: asyncio.ensure_future(self._on_download(d)))
        page.on("filechooser", lambda fc: self.events.append({"kind": "upload"}))
        page.on("dialog", lambda d: asyncio.ensure_future(self._on_dialog(d)))
        page.on("framenavigated", lambda f: self._navigated(page, f))
        self._navigated(page, page.main_frame)

    def _page_closed(self, page) -> None:
        if page in self.pages:
            self.pages.remove(page)
        if self.active is page:
            self.active = self.pages[-1] if self.pages else None
        if not self.pages:
            self.closed = True

    def _navigated(self, page, frame) -> None:
        if frame == page.main_frame:
            h = _host(frame.url)
            if h and h not in self.domains:
                self.domains.append(h)

    async def _on_download(self, download) -> None:
        self.events.append({"kind": "download", "host": _host(download.url)})
        with contextlib.suppress(Exception):
            await download.cancel()

    async def _on_dialog(self, dialog) -> None:
        self.events.append({"kind": "dialog", "type": dialog.type})
        with contextlib.suppress(Exception):
            await dialog.dismiss()

    async def _route(self, route) -> None:
        host = _host(route.request.url)
        if host in (self.allow_hosts or ()):
            await route.continue_()
        else:
            self.blocked.append(host)
            await route.abort("blockedbyclient")

    def take_events(self, kinds: Iterable[str]) -> list[dict]:
        """Remove and return the events of these kinds (the driver turns them into reasons)."""
        kinds = set(kinds)
        out = [e for e in self.events if e["kind"] in kinds]
        self.events = [e for e in self.events if e["kind"] not in kinds]
        return out

    # -- the user: pause and stop -----------------------------------------------------------------------------
    @contextlib.contextmanager
    def driving(self):
        """Wrap only the moment our own input is sent: the page reports it back as trusted events, which must not
        count as the user. Narrow on purpose: the user's Esc or mouse during a wait still counts."""
        self._driving += 1
        try:
            yield
        finally:
            self._driving -= 1
            self._ignore_until = self._now() + INPUT_ECHO_S

    def _on_signal(self, _source, token, kind) -> None:
        if token != self._token or self.closed:
            return
        now = self._now()
        if kind == "stop_button":
            self.stop = True
        elif kind == "takeover":
            self.take_over()
        elif kind == "resume":
            self.resume()
        elif self._driving or now < self._ignore_until:
            return  # our own input coming back
        elif kind == "stop":
            self.stop = True
        elif kind == "user":
            self._last_user = now
            self._push_state()

    def take_over(self) -> None:
        self._sticky = True
        self._last_user = self._now()
        self._push_state()

    def resume(self) -> None:
        self._sticky = False
        self._last_user = None
        self._push_state()

    def request_stop(self) -> None:
        self.stop = True

    def clear_stop(self) -> None:
        self.stop = False

    def paused(self) -> bool:
        if self._sticky:
            return True
        return self._last_user is not None and self._now() - self._last_user < IDLE_RELEASE_S

    def _push_state(self) -> None:
        if self.context is None:
            return
        paused = self.paused()
        js = ("(t) => window.dispatchEvent(new CustomEvent('__oculiz_state_' + t.k, {detail: {paused: t.p}}))")
        for page in list(self.pages):
            asyncio.ensure_future(self._eval_quiet(page, js, {"k": self._token, "p": paused}))

    @staticmethod
    async def _eval_quiet(page, js, arg) -> None:
        with contextlib.suppress(Exception):
            await page.evaluate(js, arg)
