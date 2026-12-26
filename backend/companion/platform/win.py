"""The Windows platform: displays.py (Win32 windows and monitors), uia.py
(UI Automation) and capture.py behind the interface. Synthetic input stays
in the Rust shell (SendInput, tagged OCULIZ_INJECTED).

The OS speaks physical pixels (the process is per-monitor DPI aware). At the
interface everything is logical points (W1): each display keeps its physical
origin and its size is divided by its DPI scale, so a point converts with the
scale of the display it is on, and mixed-DPI displays never overlap. The
overlay still speaks physical pixels: from_overlay / to_overlay convert at
that edge (routes.py), so companion.js is unchanged.
"""

from __future__ import annotations

from .base import EMPTY_WINDOW, Held, Monitor, Shot, Windows, display_of, monitor_at
from .base import NoShell, NotAttempted, Unsure
from .shell import ShellClient
from .unseen import Unseen, mark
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

    def windows_above(self, hwnd: int) -> list[dict]:
        from .. import displays

        return displays.windows_above(hwnd)

    def window_at(self, px: float, py: float) -> dict:
        from .. import displays

        return displays.window_at(px, py)

    def window_exists(self, hwnd: int) -> bool:
        import ctypes

        return bool(ctypes.windll.user32.IsWindow(hwnd))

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

    def focused(self) -> dict | None:
        from .. import uia

        return uia.focused()

    def hold_focused(self):
        from .. import uia

        return uia.hold_focused()

    def value_on(self, el):
        from .. import uia

        return uia.value_on(el)

    def set_on(self, el, text: str) -> bool:
        from .. import uia

        return uia.set_on(el, text)

    def hold_at(self, px: float, py: float):
        from .. import uia

        return uia.hold_at(px, py)

    def act_on(self, el, focus_only: bool = False) -> str:
        from .. import uia

        return uia.act_on(el, focus_only)

    def press_at(self, px: float, py: float) -> str:
        from .. import uia

        return uia.press_at(px, py)

    def focus_at(self, px: float, py: float) -> str:
        from .. import uia

        return uia.focus_at(px, py)

    def element_detail(self, px: float, py: float) -> dict | None:
        from .. import uia

        return uia.element_at(px, py)

    def value_at(self, px: float, py: float):
        from .. import uia

        return uia.value_at(px, py)

    def set_value_at(self, px: float, py: float, value: str) -> bool:
        from .. import uia

        return uia.set_value_at(px, py, value)

    def grab_area(self, rect):
        from .. import capture

        return capture.capture_area(rect)

    def grab(self, monitor: Monitor) -> Shot | None:
        from .. import capture

        return capture.capture(monitor)

    def set_clipboard(self, text: str) -> bool:
        from .. import winclip

        return winclip.set_clipboard(text)

    def get_clipboard(self) -> str | None:
        from .. import winclip

        return winclip.get_clipboard()

    def permissions(self) -> dict:
        return {"accessibility": True, "screen_recording": True}

    def open_url(self, url: str) -> None:
        import webbrowser

        webbrowser.open(url)

    def warm_up(self) -> None:
        from .. import uia

        uia.warm_up()


class DpiMap:
    """Physical pixels <-> logical points, display by display (W1)."""

    def __init__(self, physical: list[Monitor]) -> None:
        self.phys = physical
        self.log = [Monitor(m.index, m.x, m.y, round(m.w / (m.scale or 1.0)), round(m.h / (m.scale or 1.0)),
                            m.scale or 1.0, m.primary) for m in physical]
        self._by_index = {m.index: m for m in physical}

    def _phys_of(self, logical: Monitor | None) -> Monitor | None:
        return self._by_index.get(logical.index) if logical is not None else None

    # -- points ---------------------------------------------------------------
    def to_log(self, px: float, py: float) -> tuple[float, float]:
        m = monitor_at(px, py, self.phys)
        if m is None:
            return px, py
        s = m.scale or 1.0
        return m.x + (px - m.x) / s, m.y + (py - m.y) / s

    def to_phys(self, x: float, y: float) -> tuple[float, float]:
        m = self._phys_of(monitor_at(x, y, self.log))
        if m is None:
            return x, y
        s = m.scale or 1.0
        return m.x + (x - m.x) * s, m.y + (y - m.y) * s

    # -- rectangles (converted with the display holding their centre) -----------
    def rect_to_log(self, r):
        if not r:
            return r
        x, y, w, h = r
        m = monitor_at(x + w / 2, y + h / 2, self.phys)
        s = (m.scale or 1.0) if m else 1.0
        ox, oy = (m.x, m.y) if m else (0, 0)
        return [round(ox + (x - ox) / s), round(oy + (y - oy) / s), round(w / s), round(h / s)]

    def rect_to_phys(self, r):
        if not r:
            return r
        x, y, w, h = r
        m = self._phys_of(monitor_at(x + w / 2, y + h / 2, self.log))
        s = (m.scale or 1.0) if m else 1.0
        ox, oy = (m.x, m.y) if m else (0, 0)
        return [round(ox + (x - ox) * s), round(oy + (y - oy) * s), round(w * s), round(h * s)]

    def window(self, w: dict) -> dict:
        out = dict(w)
        if out.get("rect"):
            out["rect"] = self.rect_to_log(out["rect"])
        return out

    def monitor_phys(self, logical: Monitor) -> Monitor:
        return self._phys_of(logical) or logical

    def monitor_log(self, index: int) -> Monitor | None:
        return next((m for m in self.log if m.index == index), None)


class WinPlatform:
    name = "win"

    def __init__(self, src=None) -> None:
        self.src = src or WinSource()
        self.shell = ShellClient() if src is None else None  # the Rust shell's pipe (T2)
        self.unseen = Unseen(self.shell)  # bug 151

    def _map(self) -> DpiMap:
        return DpiMap(self.src.monitors() or [Monitor(0, 0, 0, 1920, 1080, 1.0, True)])

    def displays(self) -> list[Monitor]:
        return self._map().log

    def cursor(self) -> tuple[int, int]:
        x, y = self._map().to_log(*self.src.cursor())
        return round(x), round(y)

    def windows(self, area=None, point=None) -> Windows:
        """Win32's window lists are read for an area (a display): which
        windows count as open menus depends on what's above them there."""
        dm = self._map()
        mons = dm.log
        if area is None:
            x0, y0 = min(m.x for m in mons), min(m.y for m in mons)
            area = (x0, y0, max(m.x + m.w for m in mons) - x0, max(m.y + m.h for m in mons) - y0)
            parea = tuple(self._union_phys(dm))
        else:
            parea = tuple(dm.rect_to_phys(list(area)))
        stack = [dm.window(w) for w in self.src.app_windows(parea, 8)]
        stack = [dict(w, display=display_of(w.get("rect"), mons)) for w in stack]
        popups = [dict(dm.window(w), popup=True) for w in self.src.popup_windows(parea, 2)]
        popups = [dict(w, display=display_of(w.get("rect"), mons)) for w in popups]
        front = dm.window(self.src.foreground())
        front["display"] = display_of(front.get("rect"), mons)
        under = dm.window(self.src.window_at(*dm.to_phys(*point))) if point is not None else dict(EMPTY_WINDOW)
        return Windows(front=front, stack=stack, popups=popups, displays=mons, under=under)

    @staticmethod
    def _union_phys(dm: DpiMap) -> list[int]:
        x0, y0 = min(m.x for m in dm.phys), min(m.y for m in dm.phys)
        return [x0, y0, max(m.x + m.w for m in dm.phys) - x0, max(m.y + m.h for m in dm.phys) - y0]

    def shell_surfaces(self, area=None, desktop: bool = False) -> list[dict]:
        """The taskbar, and (when asked) the desktop's icons, as windows to read controls from. They are not in
        the app window lists, but Windows exposes their buttons and icons."""
        if not isinstance(self.src, WinSource):
            return []  # a recorded source: never the real shell
        from .. import displays

        dm = self._map()
        parea = tuple(dm.rect_to_phys(list(area))) if area else None
        return [dm.window(w) for w in displays.shell_surfaces(parea, desktop)]

    def snapshot(self, window: dict, area, timeout: float = 0.9, keep_unnamed: bool = False) -> list[dict]:
        if not window or not window.get("hwnd"):
            return []
        dm = self._map()
        parea = tuple(dm.rect_to_phys(list(area))) if area else area
        out = []
        for e in self.src.elements(window, parea, timeout, keep_unnamed) or []:
            e = dict(e)
            e["rect"] = dm.rect_to_log(e.get("rect"))
            out.append(e)
        return out

    def element_at(self, px: float, py: float, full: bool = False) -> dict | None:
        dm = self._map()
        hit = (self.src.element_detail if full else self.src.clickable_at)(*dm.to_phys(px, py))
        if not hit:
            return hit
        return dict(hit, rect=dm.rect_to_log(hit.get("rect")))

    def hold_at(self, px: float, py: float) -> Held | None:
        got = self.src.hold_at(*self._map().to_phys(px, py))
        if not got:
            return None
        info, ref = got
        return Held(dict(info, rect=self._map().rect_to_log(info.get("rect"))), ref)

    def hold_focused(self) -> Held | None:
        got = self.src.hold_focused()
        if not got:
            return None
        info, ref = got
        return Held(dict(info, rect=self._map().rect_to_log(info.get("rect"))), ref)

    def value_on(self, held: Held) -> str | None:
        return self.src.value_on(held.ref)

    def set_on(self, held: Held, text: str) -> bool:
        return self.src.set_on(held.ref, text)

    def act_on(self, held: Held, focus_only: bool = False, menu: bool = False) -> str:
        if menu:
            return ""  # UI Automation's own way to show a menu hasn't been checked on a Windows PC
        return self.src.act_on(held.ref, focus_only)

    def value_of(self, element: dict):
        x, y, w, h = element["rect"]
        return self.src.value_at(*self._map().to_phys(x + w / 2, y + h / 2))

    def read_clipboard(self) -> str | None:
        """The clipboard's text, for undo (phase 4); None when unreadable."""
        return self.src.get_clipboard()

    def in_text_selection(self, px: float, py: float) -> bool:
        from .. import uia

        return uia.in_selection(*self._map().to_phys(px, py))

    def covering(self, window: dict, point=None) -> dict | None:
        """What is in the way, from Win32's own order: always-on-top and tool windows too, unlike windows().stack."""
        from ... import apps
        from .shared import cover_of

        try:
            dm = self._map()
            hwnd = int(window.get("hwnd") or 0)
            above = [dm.window(w) for w in self.src.windows_above(hwnd)]
            wins = self.windows()
            now = next((w for w in [wins.front, *wins.stack] if hwnd and w.get("hwnd") == hwnd and w.get("rect")), window)
            front = wins.front if apps.canonical(str(wins.front.get("process") or "")) not in apps.OWN else None
            return cover_of([w for w in above if apps.canonical(str(w.get("process") or "")) not in apps.OWN],
                            front, now, point)
        except Exception:
            return None

    def window_exists(self, window: dict) -> bool | None:
        """Bug 118: IsWindow is true for a minimised or hidden one too."""
        try:
            hwnd = int(window.get("hwnd") or 0)
            return self.src.window_exists(hwnd) if hwnd else None
        except Exception:
            return None

    def confirm_focused(self, pid: int, cancel: bool = False) -> str:
        return "unsupported"  # UI Automation has no Enter of its own: the key goes

    def show_window(self, window: dict) -> bool:
        """F2 (tab_reuse): bring a window to the front (restored if minimised). A recorded source: False."""
        if not isinstance(self.src, WinSource):
            return False
        hwnd = int((window or {}).get("hwnd") or 0)
        if hwnd <= 0:
            return False
        try:
            return _to_front(hwnd)
        except Exception:
            return False

    def browser_page(self, window: dict, enable: bool = False) -> dict | None:
        """PR B: not read on Windows yet (the UIA document's Value pattern is a follow-up for Shahbaz to check):
        None, so "yours" mode falls back to Oculiz's own window and says so."""
        return None

    def browser_focus(self, window: dict) -> dict | None:
        return None  # bug 12: no page read on Windows yet (browser_page above)

    def document_text(self, window: dict, cap: int = 12000) -> str:
        """The whole text of the window's document or web page, scrolled away or not (UIA Text pattern, one call)."""
        from .. import uia

        return uia.document_text(int((window or {}).get("hwnd") or 0), cap=cap)

    def app_accessibility(self, pid: int) -> str:
        return "not_electron"  # PR F: nothing to switch on Windows

    def front_app(self) -> dict | None:
        """Part B: the front app (platform/front.py): app, title, focused role (UIA); no field values."""
        from . import front

        if isinstance(self.src, WinSource) and front.real_os_under_test():
            return None
        return front.read(self)

    def front_folder(self) -> str | None:
        """File Explorer's front folder (F54: Files' "this folder"), read only
        through Shell.Application (win_explorer.py); None when there's no
        Explorer window, it shows a virtual folder, or its tabs differ."""
        if not isinstance(self.src, WinSource):
            return None  # a recorded source: never the real Explorer
        from . import win_explorer

        return win_explorer.front_folder()

    def front_selection(self) -> list[str]:
        """Phase 8: File Explorer's selected items when it is the foreground window (read only)."""
        if not isinstance(self.src, WinSource):
            return []
        from . import win_explorer

        return win_explorer.front_selection()

    def perform(self, element: dict, action: str, value: str | None = None) -> bool:
        """set_value, press or focus through UI Automation. NotAttempted when
        it was refused before acting (unsupported, no element there)."""
        if not element.get("rect"):
            raise NotAttempted("no element")
        x, y, w, h = element["rect"]
        px, py = self._map().to_phys(x + w / 2, y + h / 2)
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

    def focused(self) -> dict | None:
        try:
            f = self.src.focused()
        except Exception:
            return None
        if not f or not f.get("rect"):
            return f
        return dict(f, rect=self._map().rect_to_log(f["rect"]))

    def click_receipt(self) -> dict | None:
        return self.shell.click_receipt() if self.shell is not None else None

    def windows_of(self, pid: int) -> dict | None:
        return None  # not recorded on Windows yet

    def input(self, kind: str, **args) -> bool:
        if kind == "clipboard":
            return bool(self.src.set_clipboard(str(args.get("text") or "")))
        if self.shell is None:
            raise NoShell("no shell socket")  # the overlay carries the click
        if kind == "click":
            px, py = self._map().to_phys(float(args["x"]), float(args["y"]))  # SendInput takes physical pixels
            args = {**args, "x": round(px), "y": round(py)}
        if kind == "pointer":  # Freefall parity: every point of a pointer command, to physical pixels
            m = self._map()
            for a, b in (("x", "y"), ("x2", "y2")):
                if args.get(a) is not None and args.get(b) is not None:
                    px, py = m.to_phys(float(args[a]), float(args[b]))
                    args = {**args, a: round(px), b: round(py)}
        return self.shell.input(kind, **args)  # NoShell if the socket isn't there

    # -- the overlay's edge: it speaks physical pixels ----------------------------
    # Only desktop positions are converted. A mark's x/y/w/h (x1..y2) and a
    # click's x/y are the screenshot's own pixels: the overlay places and
    # reports them against the shot's monitor, so they pass through unchanged.
    def from_overlay(self, monitor: dict | None, cursor, clicked: dict | None = None):
        dm = self._map()
        mon = None
        if monitor:
            mon = dm.monitor_log(int(monitor.get("index", -1)))
            if mon is None:
                r = dm.rect_to_log([monitor.get("x", 0), monitor.get("y", 0), monitor.get("w", 0), monitor.get("h", 0)])
                mon = Monitor(int(monitor.get("index", 0)), *r, float(monitor.get("scale") or 1.0), bool(monitor.get("primary")))
            mon = mon.to_dict()
        cur = None
        if cursor:
            cx, cy = dm.to_log(float(cursor[0]), float(cursor[1]))
            cur = [round(cx, 1), round(cy, 1)]
        return mon, cur, clicked

    def to_overlay(self, ev: dict) -> dict:
        t = ev.get("type")
        if t not in ("mark", "target", "shot", "input", "wake"):
            return ev
        dm = self._map()
        out = dict(ev)
        if t == "shot":
            m = out.get("monitor")
            if isinstance(m, dict):
                logical = dm.monitor_log(int(m.get("index", -1)))
                if logical is not None:
                    out["monitor"] = dm.monitor_phys(logical).to_dict()
            win = out.get("window")
            if isinstance(win, dict) and win.get("rect"):
                out["window"] = dict(win, rect=dm.rect_to_phys(win["rect"]))
            return out
        if t in ("mark", "target"):
            # "screen" is a target's rectangle on the desktop: the overlay
            # compares the user's click with it.
            if out.get("screen"):
                out["screen"] = dm.rect_to_phys(out["screen"])
            return out
        if out.get("x") is not None and out.get("y") is not None:  # input, wake: a point on the desktop
            px, py = dm.to_phys(float(out["x"]), float(out["y"]))
            out["x"], out["y"] = round(px, 1), round(py, 1)
        return out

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
        """A picture of one small area (logical points), or None."""
        x, y, w, h = rect
        m = self._map()
        (px, py), (qx, qy) = m.to_phys(x, y), m.to_phys(x + w, y + h)
        with self.unseen() as clean:
            return mark(self.src.grab_area((px, py, qx - px, qy - py)), clean)

    def capture(self, display: Monitor) -> Shot | None:
        """The capture is of the physical display; the Shot maps its pixels to logical points."""
        dm = self._map()
        with self.unseen() as clean:
            shot = self.src.grab(dm.monitor_phys(display))
        if shot is None:
            return None
        logical = dm.monitor_log(display.index) or display
        return Shot(b64=shot.b64, w=shot.w, h=shot.h, monitor=logical, taken_at=shot.taken_at, full=shot.full,
                    drawn_on=not clean)

    def health(self) -> dict:
        return self.src.permissions()

    def os_name(self) -> str:
        return "Windows"

    def open_url(self, url: str) -> None:
        self.src.open_url(url)

    def warm_up(self) -> None:
        self.src.warm_up()


_VK_F24 = 0x87


def _to_front(hwnd: int) -> bool:
    """Bring a window to the front and say whether it really is. Live, 17 Dec: the backend runs behind Oculiz's own
    window, and Windows ignores SetForegroundWindow from a process that isn't in front: YouTube's results opened in Edge
    behind the Claude app, and the task read the Claude app instead. The standard ways round it, in order: plain;
    joined to the front window's input (AttachThreadInput), which Windows lets bring a window forward; then
    SwitchToThisWindow, what Alt+Tab uses. Each is checked by asking Windows what is in front."""
    import ctypes
    import time as _t

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    if user32.GetForegroundWindow() == hwnd:
        return True

    def front(wait: float = 0.15) -> bool:
        t_end = _t.monotonic() + wait
        while True:
            if user32.GetForegroundWindow() == hwnd:
                return True
            if _t.monotonic() >= t_end:
                return False
            _t.sleep(0.03)

    user32.SetForegroundWindow(hwnd)
    if front():
        return True
    me = kernel32.GetCurrentThreadId()
    fg_thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    to_thread = user32.GetWindowThreadProcessId(hwnd, None)
    joined = [t for t in {fg_thread, to_thread} if t and t != me and user32.AttachThreadInput(me, t, True)]
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        for t in joined:
            user32.AttachThreadInput(me, t, False)
    if front():
        return True
    # Live, 19 Dec: all three were refused (Downloads opened behind Calculator, the AI then clicked the taskbar six
    # times). Windows lets the process that made the latest input set the front window, so Oculiz makes one: F24, a
    # key nothing uses (no menu opens, nothing is typed).
    user32.keybd_event(_VK_F24, 0, 0, 0)
    user32.keybd_event(_VK_F24, 0, 2, 0)  # KEYEVENTF_KEYUP
    user32.SetForegroundWindow(hwnd)
    if front(0.3):
        return True
    user32.SwitchToThisWindow(hwnd, True)
    return front(0.4)
