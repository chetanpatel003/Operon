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
import json
import secrets
import time
from pathlib import Path
from typing import Callable, Iterable, Optional
from urllib.parse import urlparse

from .... import paths
from .bar_js import BAR_JS
from .install import configure_env
from .launch import BrowserMissing, check_executable, launch_browser

IDLE_RELEASE_S = 2.0  # the user has "let go" when they haven't touched the window for this long
CLOSE_TIMEOUT_S = 10.0  # a browser that won't close in this long is ended
INPUT_ECHO_S = 0.3  # our own input comes back from the page a moment later: ignore it for this long


class ProfilePathError(ValueError):
    """A profile folder outside <data dir>/web-profile."""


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


def _children() -> set[int]:
    try:
        import psutil

        return {p.pid for p in psutil.Process().children()}
    except Exception:
        return set()


def _family(roots: list[int]) -> list:
    """The processes this window started and everything under them (never anything else on the computer)."""
    try:
        import psutil
    except ImportError:
        return []
    out = []
    for pid in roots:
        try:
            p = psutil.Process(pid)
            out += [p] + p.children(recursive=True)
        except Exception:
            continue
    return out


def _end(family: list) -> None:
    """Whatever of the window's own processes is still alive after a normal close is terminated, then killed."""
    try:
        import psutil

        alive = [p for p in family if p.is_running()]
        for p in alive:
            with contextlib.suppress(Exception):
                p.terminate()
        _gone, alive = psutil.wait_procs(alive, timeout=3)
        for p in alive:
            with contextlib.suppress(Exception):
                p.kill()
        psutil.wait_procs(alive, timeout=3)
    except Exception:
        pass


class Window:
    def __init__(self, *, profile_dir=None, headless: bool = False, allow_hosts: Optional[Iterable[str]] = None,
                 clock: Callable[[], float] = time.monotonic, viewport: Optional[dict] = None,
                 executable: Optional[str] = None, trace: Optional[Callable[[dict], None]] = None,
                 diagnostics: bool = False, on_bar_event: Optional[Callable[[dict], None]] = None) -> None:
        self.profile = check_profile_path(profile_dir if profile_dir is not None else profile_root() / "default")
        self.headless = headless
        self.allow_hosts = None if allow_hosts is None else frozenset(h.lower() for h in allow_hosts)
        self.viewport = viewport
        self.executable = check_executable(executable)  # None: Oculiz's managed Chromium; else a fixed installed Chrome/Edge (launch.py)
        self._trace = trace  # called once with the launch record; UIX-A wires it to the turn trace
        self.launch_record: Optional[dict] = None
        self._roots: list[int] = []  # the processes this window started (the Playwright driver), to be sure they end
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
        self._bar_js = ""
        self.diagnostics = diagnostics  # a human run: log every trusted pointer event on the bar (bar_js.py)
        self._on_bar_event = on_bar_event
        self.bar_log: list[dict] = []
        self._release_timer = None  # re-draws the bar when the user's idle release arrives

    # -- launch / close -------------------------------------------------------------------------------------
    async def open(self) -> "Window":
        try:
            from playwright.async_api import async_playwright
        except ImportError as e:
            raise BrowserMissing("Playwright isn't installed.") from e
        self.profile.mkdir(parents=True, exist_ok=True)
        configure_env()
        before = _children()
        self._pw = await async_playwright().start()
        self._roots = sorted(_children() - before)
        try:
            self.context, self.launch_record = await launch_browser(
                self._pw, profile=self.profile, headless=self.headless, viewport=self.viewport,
                allow_hosts=self.allow_hosts, executable=self.executable)
        except BaseException:
            await self._shutdown(None)
            raise
        if self._trace:
            try:
                self._trace(dict(self.launch_record))
            except Exception:
                pass
        ctx = self.context
        await ctx.expose_binding(self._name, self._on_signal)
        self._bar_js = (BAR_JS.replace("__NAME__", self._name).replace("__TOKEN__", self._token)
                        .replace("__DIAG__", "1" if self.diagnostics else "0"))
        await ctx.add_init_script(self._bar_js)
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
        """Close the window and make sure nothing it started is left running (the Playwright driver and Chromium).
        Safe to call again, and after an error."""
        self.closed = True
        ctx, self.context = self.context, None
        await self._shutdown(ctx)
        self.pages, self.active = [], None

    async def _shutdown(self, ctx) -> None:
        if self._release_timer is not None:
            self._release_timer.cancel()
            self._release_timer = None
        roots, self._roots = self._roots, []
        family = _family(roots)  # taken before closing: Chromium is a child of the driver
        if ctx is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ctx.close(), CLOSE_TIMEOUT_S)
        pw, self._pw = self._pw, None
        if pw is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(pw.stop(), CLOSE_TIMEOUT_S)
        _end(family)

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
        page.on("domcontentloaded", lambda p: asyncio.ensure_future(self._ensure_bar(p)))
        page.on("load", lambda p: asyncio.ensure_future(self._ensure_bar(p)))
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
        if kind.startswith("diag:"):
            self._diag(kind[5:])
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

    def _diag(self, raw: str) -> None:
        if not self.diagnostics:
            return
        try:
            ev = json.loads(raw)
        except ValueError:
            return
        ev["seen_at"] = time.time()
        self.bar_log = (self.bar_log + [ev])[-500:]
        if self._on_bar_event:
            try:
                self._on_bar_event(ev)
            except Exception:
                pass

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
        # a pause that ends by itself (the user let go) must change the bar back too, with nobody acting
        if self._release_timer is not None:
            self._release_timer.cancel()
            self._release_timer = None
        if paused and not self._sticky:
            self._release_timer = asyncio.get_running_loop().call_later(IDLE_RELEASE_S + 0.1, self._push_state)

    async def _ensure_bar(self, page) -> None:
        """See bar_js.py: a window.open() popup keeps its window across its first navigation, so run the bar script
        again after each load (it only puts the listeners and the bar back)."""
        if self._bar_js and not self.closed:
            await self._eval_quiet(page, self._bar_js, None)

    @staticmethod
    async def _eval_quiet(page, js, arg) -> None:
        with contextlib.suppress(Exception):
            await page.evaluate(js, arg)
