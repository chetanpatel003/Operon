"""The macOS platform: macos.py (windows, displays), ax.py (accessibility)
and capture.py behind the interface. Accessibility and CGWindowList already
work in points, which are the interface's logical units; a capture is taken
in device pixels (2x on Retina) and scaled, and Shot maps it back to points.

Synthetic input stays in the Rust shell (tagged OCULIZ_INJECTED). The OS
calls are in a source object, so tests can feed recorded data through the
same logic (platform/recorded.py).
"""

from __future__ import annotations

import os
import time
from dataclasses import replace

from .base import EMPTY_WINDOW, Held, Monitor, NotAttempted, Shot, Windows, display_of, is_full_screen, mark_menu_bar_hidden
from .base import NoShell, Unsure
from .shell import ShellClient
from .unseen import Unseen, mark
from .watch import Poller

_POPUP_LAYERS = {3, 8, 19, 101, 102}
SPACE_WAIT_S = 1.5  # bring_back: how long the slide to another Space, or out of the Dock, may take
SHOW_WAIT_S = 0.4  # show_window: how long a window may take to come forward
DOCK_HWND = -2  # the Dock's stand-in window id: it has no app window of its own


class MacSource:
    """The real OS calls."""

    def window_infos(self, on_screen_only: bool = True) -> list:
        from .. import macos

        return macos.window_infos(on_screen_only)

    def own_pids(self) -> set[int]:
        return {os.getpid(), os.getppid()}

    def bundle_id(self, pid: int) -> str:
        from .. import macos

        return macos.bundle_id(pid)

    def workspace_front(self) -> tuple[int, str]:
        from .. import macos

        return macos._workspace_front()

    def focused_window_rect(self, pid: int):
        """PR F: the app's AXFocusedWindow bounds (read only), or None."""
        from .. import ax

        return ax.focused_window_rect(pid) if pid > 0 else None

    def monitors(self) -> list[Monitor]:
        from .. import macos

        return macos.monitors()

    def cursor(self) -> tuple[int, int]:
        from .. import macos

        return macos.cursor_pos()

    def elements(self, window: dict, area, timeout: float, keep_unnamed: bool) -> list[dict]:
        from .. import ax, macos

        if window.get("pid"):
            macos.WINDOW_PID[int(window.get("hwnd") or 0)] = int(window["pid"])
        if window.get("web_root"):  # PR F: a browser page, walked from its web area
            hwnd = int(window.get("hwnd") or 0)
            win = {"hwnd": hwnd, "pid": window.get("pid") or macos.WINDOW_PID.get(hwnd),
                   "rect": window.get("rect") or macos.WINDOW_RECT.get(hwnd), "popup": False, "web_root": True}
            return ax.elements(hwnd, area, timeout=timeout, keep_unnamed=keep_unnamed, win=win)
        return ax.elements(window.get("hwnd") or 0, area, timeout=timeout, keep_unnamed=keep_unnamed)

    def dock_frame(self) -> list | None:
        from .. import ax

        return ax.dock_frame()

    def dock_elements(self, area, timeout: float) -> list[dict]:
        from .. import ax

        return ax.dock_elements(area, timeout)

    def clickable_at(self, px: float, py: float) -> dict | None:
        from .. import ax

        return ax.clickable_at(px, py)

    def focused(self) -> dict | None:
        from .. import ax

        return ax.focused()

    def hold_focused(self):
        from .. import ax

        return ax.hold_focused()

    def value_on(self, el):
        from .. import ax

        return ax.value_on(el)

    def set_on(self, el, text: str) -> bool:
        from .. import ax

        return ax.set_on(el, text)

    def hold_at(self, px: float, py: float):
        from .. import ax

        return ax.hold_at(px, py)

    def act_on(self, el, focus_only: bool = False, menu: bool = False) -> str:
        from .. import ax

        return ax.act_on(el, focus_only, menu=menu)

    def in_selection(self, px: float, py: float) -> bool:
        from .. import ax

        return ax.in_selection(px, py)

    def press_at(self, px: float, py: float) -> str:
        from .. import ax

        return ax.press_at(px, py)

    def has_at(self, pid: int, px: float, py: float) -> bool | None:
        from .. import ax

        return ax.has_at(pid, px, py)

    def act_in(self, pid: int, px: float, py: float, what: str, want: dict, value: str = "") -> str:
        from .. import ax

        return ax.act_in(pid, px, py, what, want, value)

    def focus_at(self, px: float, py: float) -> str:
        from .. import ax

        return ax.focus_at(px, py)

    def confirm_focused(self, pid: int, cancel: bool = False) -> str:
        from .. import ax

        return ax.confirm_focused(pid, cancel)

    def element_detail(self, px: float, py: float) -> dict | None:
        from .. import ax

        return ax.element_at(px, py)

    def value_at(self, px: float, py: float):
        from .. import ax

        return ax.value_at(px, py)

    def set_value_at(self, px: float, py: float, value: str) -> bool:
        from .. import ax

        return ax.set_value_at(px, py, value)

    def overlay_unseen(self) -> bool:
        from .. import macos

        return macos.overlay_unseen(macos.window_infos())

    def grab_area(self, rect):
        from .. import capture

        return capture.capture_area(rect)

    def grab(self, monitor: Monitor) -> Shot | None:
        from .. import capture

        return capture.capture(monitor)

    def set_clipboard(self, text: str) -> bool:
        from .. import macos

        return macos.set_clipboard(text)

    def get_clipboard(self) -> str | None:
        from .. import macos

        return macos.get_clipboard()

    def permissions(self) -> dict:
        from .. import macos

        return macos.permissions()

    def open_url(self, url: str) -> None:
        import webbrowser

        webbrowser.open(url)

    def warm_up(self) -> None:
        from .. import ax

        ax.warm_up()


class MacPlatform:
    name = "mac"

    def __init__(self, src=None) -> None:
        self.src = src or MacSource()
        # The Rust shell's socket (T2); none for a recorded source (tests never reach a real socket).
        self.shell = ShellClient() if src is None else None
        self.unseen = Unseen(self.shell, self.src.overlay_unseen if src is None else None)  # bug 151

    # -- displays -------------------------------------------------------------
    def displays(self) -> list[Monitor]:
        return self.src.monitors() or [Monitor(0, 0, 0, 1440, 900, 1.0, True)]

    def cursor(self) -> tuple[int, int]:
        return self.src.cursor()

    # -- windows --------------------------------------------------------------
    def windows(self, area=None, point=None) -> Windows:
        from .. import macos

        mons = self.displays()
        wins = macos.parse_windows(self.src.window_infos(), self.src.own_pids(), self.src.bundle_id)
        for w in wins:
            w["display"] = display_of(w["rect"], mons)
        has_app_window = any(w["layer"] == 0 for w in wins)
        focused = None
        if has_app_window:  # PR F: the front app's own focused window beats a helper strip in z-order (Chrome)
            pid = int((self.src.workspace_front() or (0, ""))[0] or 0)
            read = getattr(self.src, "focused_window_rect", None)
            rect = read(pid) if callable(read) and pid else None
            focused = (pid, rect) if rect else None
        front = macos.front_window(wins, (0, "") if has_app_window else self.src.workspace_front(), focused)
        front["display"] = display_of(front.get("rect"), mons)
        stack = [macos._public(w, display=w["display"]) for w in wins if w["layer"] == 0]
        popups = [macos._public(w, display=w["display"], popup=True) for w in wins if w["layer"] in _POPUP_LAYERS]
        everything = Windows(front=front, stack=stack, popups=popups, displays=mons)
        under = everything.at(*point) if point is not None else dict(EMPTY_WINDOW)
        if under.get("hwnd"):  # a strip an app keeps over the top of its page is that page's window (macos.main_window)
            under = dict(macos.main_window(under, stack))
        if area is not None:
            stack, popups = everything.on(area, limit=len(stack)), everything.popups_on(area, limit=len(popups))
        return Windows(front=front, stack=stack, popups=popups, displays=mons, under=under)

    # -- controls -------------------------------------------------------------
    def shell_surfaces(self, area=None, desktop: bool = False) -> list[dict]:
        """The Dock, when it is on this display (a hidden auto-hide Dock sits off the screen). The menu bar is
        already read with the front window; the desktop's icons aren't read yet."""
        frame = getattr(self.src, "dock_frame", None)  # a recorded source has none: never the real Dock
        rect = frame() if frame else None
        if not rect:
            return []
        if area is not None:
            ax_, ay, aw, ah = area
            x, y, w, h = rect
            if min(x + w, ax_ + aw) - max(x, ax_) < 20 or min(y + h, ay + ah) - max(y, ay) < 20:
                return []
        return [{"hwnd": DOCK_HWND, "title": "Dock", "process": "Dock", "surface": "taskbar", "rect": list(rect),
                 "display": display_of(rect, self.displays())}]

    def snapshot(self, window: dict, area, timeout: float = 0.9, keep_unnamed: bool = False) -> list[dict]:
        if not window or not window.get("hwnd"):
            return []
        if window.get("hwnd") == DOCK_HWND:
            return self.src.dock_elements(area, timeout) or []
        if window.get("popup"):
            from .. import macos

            macos.POPUP_HWNDS.add(int(window["hwnd"]))
        els = self.src.elements(window, area, timeout, keep_unnamed) or []
        mons = self.displays()
        mon = next((m for m in mons if m.index == window.get("display")), None)
        if mon is None and window.get("rect"):
            mon = next((m for m in mons if m.index == display_of(window["rect"], mons)), None)
        if is_full_screen(window.get("rect"), mon):
            mark_menu_bar_hidden(els, mon)  # F17: the menu bar is auto-hidden in full screen
        return els

    def other_spaces(self) -> list[dict]:
        """App windows that exist but aren't on screen: on another Space (or
        minimised). macOS can't capture them without switching to them, which
        Oculiz never does (F18)."""
        from .. import macos

        wins = macos.parse_windows(self.src.window_infos(on_screen_only=False), self.src.own_pids(), self.src.bundle_id)
        return [macos._public(w, on_screen=False) for w in wins if w["layer"] == 0 and not w.get("on_screen", True)]

    def element_at(self, px: float, py: float, full: bool = False) -> dict | None:
        return self.src.element_detail(px, py) if full else self.src.clickable_at(px, py)

    def hold_at(self, px: float, py: float) -> Held | None:
        got = self.src.hold_at(px, py)
        if not got:
            return None
        info, ref = got
        return Held(dict(info), ref)

    def hold_focused(self) -> Held | None:
        got = self.src.hold_focused()
        if not got:
            return None
        info, ref = got
        return Held(dict(info), ref)

    def value_on(self, held: Held) -> str | None:
        return self.src.value_on(held.ref)

    def set_on(self, held: Held, text: str) -> bool:
        return self.src.set_on(held.ref, text)

    def act_on(self, held: Held, focus_only: bool = False, menu: bool = False) -> str:
        return self.src.act_on(held.ref, focus_only, menu)

    def value_of(self, element: dict):
        x, y, w, h = element["rect"]
        return self.src.value_at(x + w / 2, y + h / 2)

    def read_clipboard(self) -> str | None:
        """The clipboard's text, for undo (phase 4); None when unreadable."""
        return self.src.get_clipboard()

    def in_text_selection(self, px: float, py: float) -> bool:
        return bool(self.src.in_selection(px, py))

    def covering(self, window: dict, point=None) -> dict | None:
        """What is in the way, from the window server's list: every level, unlike windows().stack."""
        from .. import macos
        from .shared import cover_of

        try:
            wins = macos.parse_windows(self.src.window_infos(), self.src.own_pids(), self.src.bundle_id)
            at = next((i for i, w in enumerate(wins) if w["hwnd"] == window.get("hwnd")), None)
            now = dict(window, rect=wins[at]["rect"]) if at is not None else window
            above = [macos._public(w, level=w["layer"], floating=w["layer"] > 0) for w in wins[:at]]
            return cover_of(above, self.windows().front, now, point)
        except Exception:
            return None

    def window_exists(self, window: dict) -> bool | None:
        """Bug 118: its number in the window server's full list, which has minimised and hidden windows and other Spaces'
        too. An app that keeps a closed window for later leaves it there, just like a hidden one: that is True."""
        try:
            infos = self.src.window_infos(on_screen_only=False)
            hwnd, pid = int(window.get("hwnd") or 0), int(window.get("pid") or 0)
            if not infos or not hwnd:
                return None
            return any(int(w.get("kCGWindowNumber") or 0) == hwnd
                       and (not pid or int(w.get("kCGWindowOwnerPID") or 0) == pid) for w in infos)
        except Exception:
            return None

    def floating_at(self, window: dict, point) -> bool | None:
        """Bug 34. The window server gives every window's level and place, but not whether it is see-through or empty
        at a point (the Dock's covers the whole display): its app is asked what it has there. None when one can't say
        and no other has anything. Whether a window lets clicks pass, macOS doesn't tell: it counts as there."""
        from .. import macos

        told = [self.src.has_at(pid, *point) for pid in
                macos.floating_over(self.src.window_infos(), self.src.own_pids(), window, point, self.src.bundle_id)]
        return True if True in told else None if None in told else False

    def show_window(self, window: dict) -> bool:
        """Bring this window to the front: raised over its app's other windows (by Accessibility, matched by its bounds
        and title), and its app activated. Activating the app alone brings whichever of its windows was last used. True
        once its app is in front. A recorded source: False."""
        if not isinstance(self.src, MacSource):
            return False
        pid = int((window or {}).get("pid") or 0)
        if pid <= 0:
            return False
        try:
            from AppKit import NSRunningApplication

            from .. import ax

            if self._on_top_not_active(window, pid) and self._activated(window, pid):
                return True
            raised = ax.raise_window(pid, *self._now(window))
            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if not (app is not None and app.activateWithOptions_(2)) and not raised:  # ...IgnoringOtherApps
                return False
            end = time.monotonic() + SHOW_WAIT_S
            while time.monotonic() < end:  # the window server puts it there a moment later
                front = self.windows().front or {}
                if int(front.get("pid") or 0) == pid and (not raised or front.get("hwnd") == window.get("hwnd")):
                    break
                time.sleep(0.03)
            return True
        except Exception:
            return False

    def bring_back(self, window: dict) -> bool:
        """A window that isn't on the screen (another Space, minimised, its app hidden), on the screen: True only once
        it is seen there. Bug 159 (live, 25 Dec): macOS made the app active and didn't go to its full-screen Space."""
        if not isinstance(self.src, MacSource):
            return False
        from .. import ax

        pid, hwnd = int((window or {}).get("pid") or 0), int((window or {}).get("hwnd") or 0)
        rect, title = window.get("rect"), str(window.get("title") or "")
        if pid <= 0 or not hwnd:
            return False

        def here() -> bool:
            end = time.monotonic() + SPACE_WAIT_S
            while True:
                if any(int(w.get("hwnd") or 0) == hwnd for w in self.windows().stack):
                    return True
                if time.monotonic() >= end:
                    return False
                time.sleep(0.05)
        try:
            ax.unhide(pid)
            ax.restore_window(pid, rect, title)
            self.show_window(window)
            return here() or (ax.pick_in_window_menu(pid, title) and here())
        except Exception:
            return False

    def _on_top_not_active(self, window: dict, pid: int) -> bool:
        """Bug 64: no window is over this one, and it is its app's first, but another app is the active one. A window
        of an app that is active already is raised as before (a browser's page gets the keyboard back that way)."""
        from .. import ax, macos

        hwnd, stack = int(window.get("hwnd") or 0), self.windows().stack
        mine = next((w for w in stack if hwnd and w.get("hwnd") == hwnd), None)
        if mine is None or ax.is_active(pid) is not False:
            return False
        x, y, w, h = mine["rect"]
        for o in stack[:stack.index(mine)]:
            if macos.main_window(o, stack).get("hwnd") == hwnd:
                continue  # a strip an app keeps over the top of its own window
            ox, oy, ow, oh = o["rect"]
            if o.get("pid") == pid or (ox < x + w and x < ox + ow and oy < y + h and y < oy + oh):
                return False
        return True

    def _activated(self, window: dict, pid: int) -> bool:
        """The app made active, with nothing raised: True once it is, with this window in front."""
        from .. import ax

        ax.make_active(pid)
        end = time.monotonic() + SHOW_WAIT_S
        while True:
            if ax.is_active(pid) and int((self.windows().front or {}).get("hwnd") or 0) == int(window.get("hwnd") or 0):
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.03)

    def document_text(self, window: dict, cap: int = 12000) -> str:
        """The whole text of the window's document or page. TODO(Mac, Chetan): the AXWebArea's or AXTextArea's text
        (AXValue, or AXStringForRange over AXNumberOfCharacters), capped; "" until then (the screen is used, as before)."""
        return ""

    def browser_page(self, window: dict, enable: bool = False) -> dict | None:
        """PR B: the page in a browser window (ax.browser_page): url, web_rect, focus_in_page, secure_focus, back,
        address. Read only. A recorded source: None."""
        if not isinstance(self.src, MacSource):
            return None
        from .. import ax

        pid = int((window or {}).get("pid") or 0)
        if pid <= 0:
            return None
        rect, title = self._now(window)
        return ax.browser_page(pid, rect, title=title)

    def browser_focus(self, window: dict) -> dict | None:
        """Bug 12: where the keyboard is in a browser window's page (ax.page_focus), without walking the window: what a
        key press needs. None when focus isn't inside this window's page or can't be read: then browser_page decides.
        Read only. A recorded source: None."""
        if not isinstance(self.src, MacSource):
            return None
        from .. import ax

        pid = int((window or {}).get("pid") or 0)
        if pid <= 0:
            return None
        rect, title = self._now(window)
        return ax.page_focus(pid, rect, title=title)

    def _now(self, window: dict) -> tuple:
        """This window's bounds and title as they are now (a page changes its window's title, and the user may have
        moved it); as given, with no title, when it isn't on the screen."""
        try:
            hwnd = int((window or {}).get("hwnd") or 0)
            w = next((w for w in self.windows().stack if hwnd and int(w.get("hwnd") or 0) == hwnd), None)
        except Exception:
            w = None
        return (w.get("rect"), str(w.get("title") or "")) if w else ((window or {}).get("rect"), "")

    def app_accessibility(self, pid: int) -> str:
        """PR F: an Electron app's tree switched on, once per process ("on", "unsupported", "not_electron",
        "failed"). Never a browser. A recorded source: "not_electron"."""
        if not isinstance(self.src, MacSource) or pid <= 0:
            return "not_electron"
        from .. import ax

        return ax.electron_accessibility(pid)

    def front_app(self) -> dict | None:
        """Part B: the front app (platform/front.py): app, title, focused role (AX); no field values."""
        from . import front

        if isinstance(self.src, MacSource) and front.real_os_under_test():
            return None
        return front.read(self)

    def front_folder(self) -> str | None:
        """Finder's front window's folder (phase 7, Files: "this folder"), read
        through Accessibility only (its AXDocument, a file URL); None when
        Finder has no window, doesn't say, or Accessibility isn't allowed."""
        if not isinstance(self.src, MacSource):
            return None  # a recorded source: never the real Finder
        try:
            from urllib.parse import unquote, urlparse

            from AppKit import NSRunningApplication

            from .. import ax

            apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.finder")
            if not apps:
                return None
            app = ax._app(apps[0].processIdentifier())
            for win in [ax._attr(app, "AXMainWindow"), ax._attr(app, "AXFocusedWindow"),
                        *list(ax._attr(app, "AXWindows") or [])[:1]]:
                doc = ax._attr(win, "AXDocument") if win is not None else None
                if isinstance(doc, str) and doc.startswith("file://"):
                    path = unquote(urlparse(doc).path)
                    return path.rstrip("/") or "/"
        except Exception:
            return None
        return None

    def front_selection(self) -> list[str]:
        """Phase 8: "open this file": Finder's selected items when Finder is the front app, read through
        Accessibility only (the focused view's selected rows or icons, each named by its file URL or,
        failing that, its name inside the front folder). [] otherwise: the request goes to Look."""
        if not isinstance(self.src, MacSource):
            return []
        try:
            from urllib.parse import unquote, urlparse

            from AppKit import NSWorkspace

            from .. import ax

            front = NSWorkspace.sharedWorkspace().frontmostApplication()
            if front is None or str(front.bundleIdentifier() or "") != "com.apple.finder":
                return []
            folder = self.front_folder()
            app = ax._app(front.processIdentifier())
            view = ax._attr(app, "AXFocusedUIElement")
            items = list(ax._attr(view, "AXSelectedRows") or ax._attr(view, "AXSelectedChildren") or [])[:20] \
                if view is not None else []
            out = []
            for it in items:
                url = ax._attr(it, "AXURL") or ax._attr(it, "AXDocument")
                url = str(url) if url is not None else ""
                if url.startswith("file://"):
                    out.append(unquote(urlparse(url).path).rstrip("/") or "/")
                    continue
                name = _first_text(ax, it)
                if name and folder:
                    out.append(os.path.join(folder, name))
            return out
        except Exception:
            return []

    def perform(self, element: dict, action: str, value: str | None = None) -> bool:
        """set_value, press or focus through Accessibility. NotAttempted when
        it was refused before acting (unsupported, no element there)."""
        if not element.get("rect"):
            raise NotAttempted("no element")
        x, y, w, h = element["rect"]
        px, py = element.get("at") or (x + w / 2, y + h / 2)
        if element.get("in_app") and action in ("set_value", "press", "focus"):
            r = self.src.act_in(int(element["in_app"]), px, py, action, element, value or "")
            if r == "unsure":
                raise Unsure(action)
            if r not in ("ran", "failed"):
                raise NotAttempted(r)
            return r == "ran"
        if action == "set_value":
            r = self.src.set_value_at(px, py, value or "")
            if r is None:
                raise Unsure(action)
            return bool(r)
        if action in ("press", "focus"):
            r = (self.src.press_at if action == "press" else self.src.focus_at)(px, py)
            if r == "unsure":
                raise Unsure(action)
            if r != "ran":
                raise NotAttempted(r)
            return True
        raise NotAttempted(f"{action}: not supported")

    def confirm_focused(self, pid: int, cancel: bool = False) -> str:
        """Enter (cancel: Escape) on the focused field of app `pid` by Accessibility: "ran", "unsupported",
        "gone" or "unsure" (it may have run)."""
        try:
            return str(self.src.confirm_focused(pid, cancel) or "unsupported")
        except Exception:
            return "unsupported"

    def focused(self) -> dict | None:
        """The element with keyboard focus (phase 5's check and keyboard way)."""
        try:
            return self.src.focused()
        except Exception:
            return None

    def from_overlay(self, monitor, cursor, clicked=None):
        return monitor, cursor, clicked  # the overlay already speaks logical points here

    def to_overlay(self, ev: dict) -> dict:
        return ev

    def click_receipt(self) -> dict | None:
        return self.shell.click_receipt() if self.shell is not None else None

    def windows_of(self, pid: int) -> dict | None:
        """The window list alone, no Accessibility."""
        infos = self.src.window_infos()
        return {int(w.get("kCGWindowNumber") or 0): str(w.get("kCGWindowName") or "") for w in infos
                if int(w.get("kCGWindowOwnerPID") or 0) == pid} if infos else None

    def input(self, kind: str, **args) -> bool:
        if kind == "clipboard":
            return bool(self.src.set_clipboard(str(args.get("text") or "")))
        if self.shell is None:
            raise NoShell("no shell socket")  # the overlay carries the click
        return self.shell.input(kind, **args)  # NoShell if the socket isn't there

    def watch(self, kinds, callback, element: dict | None = None):
        """Key pressed, clicks and focus from the shell socket; window opened,
        value changed (and focus, when there is no shell) by polling."""
        kinds = set(kinds)
        stops = []
        from_shell = kinds & {"key_pressed", "click", "focus_changed"}
        if from_shell and self.shell is not None:
            try:
                stops.append(self.shell.watch(lambda e: callback(e) if e["kind"] in from_shell else None))
                kinds -= from_shell
            except NoShell:
                kinds -= {"key_pressed", "click"}  # only the shell sees input
        if kinds:
            stops.append(Poller(self, kinds, callback, element).start())

        def stop() -> None:
            for s in stops:
                s()

        return stop

    def capture_area(self, rect):
        """A picture of one small area (logical points), or None. Never with Oculiz's own drawings in it."""
        with self.unseen() as clean:
            return mark(self.src.grab_area(rect), clean)

    def capture(self, display: Monitor) -> Shot | None:
        with self.unseen() as clean:
            shot = self.src.grab(display)
        return shot if clean or shot is None else replace(shot, drawn_on=True)

    def health(self) -> dict:
        return self.src.permissions()

    def os_name(self) -> str:
        return "macOS"

    def open_url(self, url: str) -> None:
        self.src.open_url(url)

    def warm_up(self) -> None:
        self.src.warm_up()

    def open_settings(self, pane: str) -> bool:
        """System Settings on the Privacy pane the companion needs (the user grants it)."""
        from .. import macos

        return macos.open_settings(pane)


def _first_text(ax, el, depth: int = 0) -> str:
    """The first text inside a Finder row or icon (its file name); "" when none within 3 levels."""
    if el is None or depth > 3:
        return ""
    role = str(ax._attr(el, "AXRole") or "")
    if role in ("AXTextField", "AXStaticText"):
        v = ax._attr(el, "AXValue") or ax._attr(el, "AXTitle")
        if isinstance(v, str) and v.strip():
            return v.strip()
    for c in list(ax._attr(el, "AXChildren") or [])[:6]:
        t = _first_text(ax, c, depth + 1)
        if t:
            return t
    return ""
