"""The Windows platform: displays.py (Win32 windows and monitors), uia.py
(UI Automation) and capture.py behind the interface. Synthetic input stays
in the Rust shell (SendInput, tagged OCULIZ_INJECTED).

Step (c) keeps today's behaviour (physical pixels, as before); step (g)
converts to logical points inside, with each monitor's DPI scale.
"""

from __future__ import annotations

from .base import EMPTY_WINDOW, Monitor, Shot, Windows, display_of
from .base import NoShell
from .shell import ShellClient
from .watch import Poller


class WinSource:
    """The real OS calls."""

    def monitors(self) -> list[Monitor]:
        from .. import displays

        displays.enable_dpi_awareness()
        return displays.monitors()

    def cursor(self) -> tuple[int, int]:
        from .. import displays

        return displays.cursor_pos()

    def foreground(self) -> dict:
        from .. import displays

        return displays.foreground_window()

    def window_at(self, px: float, py: float) -> dict:
        from .. import displays

        return displays.window_at(px, py)

    def app_windows(self, area, limit: int) -> list[dict]:
        from .. import displays

        return displays.app_windows(area, limit=limit)

    def popup_windows(self, area, limit: int) -> list[dict]:
        from .. import displays

        return displays.popup_windows(area, limit=limit)

    def elements(self, window: dict, area, timeout: float, keep_unnamed: bool) -> list[dict]:
        from .. import uia

        return uia.elements(window.get("hwnd") or 0, area, timeout=timeout, keep_unnamed=keep_unnamed)

    def clickable_at(self, px: float, py: float) -> dict | None:
        from .. import uia

        return uia.clickable_at(px, py)

    def value_at(self, px: float, py: float):
        from .. import uia

        return uia.value_at(px, py)

    def set_value_at(self, px: float, py: float, value: str) -> bool:
        from .. import uia

        return uia.set_value_at(px, py, value)

    def grab(self, monitor: Monitor) -> Shot | None:
        from .. import capture

        return capture.capture(monitor)

    def set_clipboard(self, text: str) -> bool:
        from .. import winclip

        return winclip.set_clipboard(text)

    def permissions(self) -> dict:
        return {"accessibility": True, "screen_recording": True}

    def open_url(self, url: str) -> None:
        import webbrowser

        webbrowser.open(url)

    def warm_up(self) -> None:
        from .. import uia

        uia.warm_up()


class WinPlatform:
    name = "win"

    def __init__(self, src=None) -> None:
        self.src = src or WinSource()
        self.shell = ShellClient() if src is None else None  # the Rust shell's pipe (T2)

    def displays(self) -> list[Monitor]:
        return self.src.monitors() or [Monitor(0, 0, 0, 1920, 1080, 1.0, True)]

    def cursor(self) -> tuple[int, int]:
        return self.src.cursor()

    def windows(self, area=None, point=None) -> Windows:
        """Win32's window lists are read for an area (a display): which
        windows count as open menus depends on what's above them there."""
        mons = self.displays()
        if area is None:
            x0, y0 = min(m.x for m in mons), min(m.y for m in mons)
            area = (x0, y0, max(m.x + m.w for m in mons) - x0, max(m.y + m.h for m in mons) - y0)
        stack = [dict(w, display=display_of(w.get("rect"), mons)) for w in self.src.app_windows(area, 8)]
        popups = [dict(w, display=display_of(w.get("rect"), mons), popup=True) for w in self.src.popup_windows(area, 2)]
        front = dict(self.src.foreground())
        front["display"] = display_of(front.get("rect"), mons)
        under = dict(self.src.window_at(*point)) if point is not None else dict(EMPTY_WINDOW)
        return Windows(front=front, stack=stack, popups=popups, displays=mons, under=under)

    def snapshot(self, window: dict, area, timeout: float = 0.9, keep_unnamed: bool = False) -> list[dict]:
        if not window or not window.get("hwnd"):
            return []
        return self.src.elements(window, area, timeout, keep_unnamed) or []

    def element_at(self, px: float, py: float) -> dict | None:
        return self.src.clickable_at(px, py)

    def value_of(self, element: dict):
        x, y, w, h = element["rect"]
        return self.src.value_at(x + w / 2, y + h / 2)

    def perform(self, element: dict, action: str, value: str | None = None) -> bool:
        if action == "set_value" and element.get("rect"):
            x, y, w, h = element["rect"]
            return bool(self.src.set_value_at(x + w / 2, y + h / 2, value or ""))
        return False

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

    def capture(self, display: Monitor) -> Shot | None:
        return self.src.grab(display)

    def health(self) -> dict:
        return self.src.permissions()

    def os_name(self) -> str:
        return "Windows"

    def open_url(self, url: str) -> None:
        self.src.open_url(url)

    def warm_up(self) -> None:
        self.src.warm_up()
