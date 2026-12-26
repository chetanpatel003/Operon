"""The platform interface and its data: displays, windows, controls and
screenshots, all in logical screen points. No OS code here.

Window dicts: {title, app, bundle_id, process, rect: [x, y, w, h], hwnd, pid,
display, popup?}. `app` is the real name ("Finder"); `process` is the key
Oculiz's app tables use (see backend/apps.py). Element dicts: {kind, name,
rect, enabled, state?, value?, password?, popup?, path?, dialog?}. `dialog`
(phase 5): the element is in a "sheet", "dialog", "popover" or "alert".
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Protocol, runtime_checkable

# -- displays ------------------------------------------------------------------


@dataclass(frozen=True)
class Monitor:
    """One display, in logical points (scale = device pixels per point)."""
    index: int
    x: int
    y: int
    w: int
    h: int
    scale: float = 1.0
    primary: bool = False

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Monitor":
        return cls(
            index=int(d.get("index", 0)),
            x=int(round(float(d["x"]))),
            y=int(round(float(d["y"]))),
            w=max(1, int(round(float(d["w"])))),
            h=max(1, int(round(float(d["h"])))),
            scale=float(d.get("scale") or 1.0),
            primary=bool(d.get("primary", False)),
        )


def monitor_at(px: float, py: float, mons: list[Monitor]) -> Monitor | None:
    """The display holding the point, else the nearest one."""
    if not mons:
        return None
    for m in mons:
        if m.contains(px, py):
            return m

    def dist(m: Monitor) -> float:
        cx = min(max(px, m.x), m.x + m.w)
        cy = min(max(py, m.y), m.y + m.h)
        return (cx - px) ** 2 + (cy - py) ** 2

    return min(mons, key=dist)


# -- screenshots ---------------------------------------------------------------
MAX_EDGE = 1280  # long edge of the image the model sees


def scaled_size(w: int, h: int, max_edge: int = MAX_EDGE) -> tuple[int, int]:
    scale = min(1.0, max_edge / max(w, h))
    return max(1, round(w * scale)), max(1, round(h * scale))


@dataclass
class Shot:
    """A screenshot of one display, scaled for the model. The model answers
    in the image's own pixels; to_screen/to_shot convert to and from screen
    coordinates (the monitor's space)."""
    b64: str
    w: int  # scaled image size: the model's coordinate space
    h: int
    monitor: Monitor
    taken_at: float = field(default_factory=time.time)
    # The full-size capture, kept in memory for on-device text reading only (never uploaded, stored or traced).
    full: object | None = field(default=None, repr=False, compare=False)
    text_index: object | None = field(default=None, repr=False, compare=False)
    drawn_on: bool = False  # bug 151: Oculiz's own windows couldn't be left out, so its drawings may be in it

    @property
    def sx(self) -> float:
        """Screen units per screenshot pixel, horizontally."""
        return self.monitor.w / self.w

    @property
    def sy(self) -> float:
        return self.monitor.h / self.h

    def to_shot(self, px: float, py: float) -> tuple[float, float]:
        """Screen point -> screenshot coordinates."""
        return ((px - self.monitor.x) / self.sx, (py - self.monitor.y) / self.sy)

    def to_screen(self, x: float, y: float) -> tuple[float, float]:
        """Screenshot coordinates -> screen point."""
        return (self.monitor.x + x * self.sx, self.monitor.y + y * self.sy)

    def meta(self) -> dict:
        return {"w": self.w, "h": self.h, "monitor": self.monitor.to_dict()}


# -- coordinates ---------------------------------------------------------------
def to_logical(rect, scale: float, origin=(0, 0)) -> list[int]:
    """A device-pixel rectangle [x, y, w, h] -> logical points. `origin` is
    the display's device origin, and its logical origin is origin / scale."""
    if rect is None:
        return None
    s = scale or 1.0
    x, y, w, h = rect
    ox, oy = origin
    return [round(ox / s + (x - ox) / s), round(oy / s + (y - oy) / s), round(w / s), round(h / s)]


def to_device(rect, scale: float, origin=(0, 0)) -> list[int]:
    """Logical points -> device pixels (the inverse of to_logical)."""
    if rect is None:
        return None
    s = scale or 1.0
    x, y, w, h = rect
    ox, oy = origin
    return [round(ox + (x - ox / s) * s), round(oy + (y - oy / s) * s), round(w * s), round(h * s)]


# -- windows -------------------------------------------------------------------
EMPTY_WINDOW = {"title": "", "app": "", "process": "", "rect": None, "hwnd": 0}


class NoShell(Exception):
    """input(): the Rust shell's socket isn't there (or refused us), so nothing
    was sent; the caller may use the overlay instead (T2)."""


class NotAttempted(Exception):
    """perform() or input() refused before acting: the action isn't
    supported there, the element is gone, or focus isn't on it. Nothing
    happened, so trying the next way is not a retry (phase 5)."""


def _overlap(rect, area) -> float:
    x, y, w, h = rect
    ax, ay, aw, ah = area
    ix = max(0, min(x + w, ax + aw) - max(x, ax))
    iy = max(0, min(y + h, ay + ah) - max(y, ay))
    return ix * iy


class Unsure(Exception):
    """perform() got no answer in time: the action may have run, or may run yet. Never tried another way."""


@dataclass
class Held:
    """The element that was at a point, kept itself (`ref`, the OS's own object) and not only its place, so it can still
    be acted on after something else has come over it. `info`: as element_at(full=True)."""
    info: dict
    ref: object = field(default=None, repr=False)


@dataclass
class Windows:
    """What is open, front to back: `front` is the user's active window
    (never Oculiz's own type box or overlay), `stack` the app windows in
    z-order, `popups` open menus, dropdowns and popovers, `under` the window
    under the point asked about. Asked for an area (a display), `stack` and
    `popups` hold what is on it. Each window carries the index of the
    display it is on."""
    front: dict
    stack: list[dict]
    popups: list[dict]
    displays: list[Monitor]
    under: dict = field(default_factory=lambda: dict(EMPTY_WINDOW))  # the window under the point asked about

    def at(self, px: float, py: float) -> dict:
        """The app window under a point (big enough to be a real window)."""
        for w in self.stack:
            r = w.get("rect")
            if r and r[2] >= 120 and r[3] >= 80 and r[0] <= px < r[0] + r[2] and r[1] <= py < r[1] + r[3]:
                return dict(w)
        return dict(EMPTY_WINDOW)

    def on(self, area, limit: int = 3) -> list[dict]:
        """App windows covering a real part of an area (a display), front first."""
        aw, ah = area[2], area[3]
        return [dict(w) for w in self.stack if w.get("rect") and _overlap(w["rect"], area) >= 0.08 * aw * ah][:limit]

    def popups_on(self, area, limit: int = 2) -> list[dict]:
        aw, ah = area[2], area[3]
        out = []
        for w in self.popups:
            r = w.get("rect")
            if r and _overlap(r, area) >= 24 * 12 and r[2] * r[3] <= 0.6 * aw * ah:
                out.append(dict(w, popup=True))
        return out[:limit]


def display_of(rect, mons: list[Monitor]) -> int:
    """The index of the display holding most of a window."""
    if not rect or not mons:
        return 0
    best = max(mons, key=lambda m: _overlap(rect, (m.x, m.y, m.w, m.h)))
    if _overlap(rect, (best.x, best.y, best.w, best.h)) <= 0:
        best = monitor_at(rect[0] + rect[2] / 2, rect[1] + rect[3] / 2, mons) or best
    return best.index


# -- full screen (F17) -------------------------------------------------------------
MENU_BAR_H = 40  # points: the macOS menu bar strip, generously


def is_full_screen(rect, monitor: Monitor | None) -> bool:
    """A window covering its whole display, menu bar strip included: macOS
    hides the menu bar then, until the pointer goes to the top."""
    if not rect or monitor is None:
        return False
    x, y, w, h = rect
    return (abs(x - monitor.x) <= 2 and abs(y - monitor.y) <= 2
            and w >= monitor.w - 4 and h >= monitor.h - 4)


def mark_menu_bar_hidden(elements: list[dict], monitor: Monitor) -> list[dict]:
    """Menu-bar items (File, Edit, ...) get state "hidden": they are in the
    tree but not on screen until the user reveals the menu bar."""
    for e in elements:
        path = e.get("path") or []
        in_bar = bool(path) and str(path[0]).startswith("menubar")
        if not path:
            r = e.get("rect") or [0, 0, 0, 0]
            in_bar = e.get("kind") == "menuitem" and monitor.y <= r[1] < monitor.y + MENU_BAR_H and r[3] <= MENU_BAR_H
        if in_bar:
            state = [s for s in (e.get("state") or []) if s != "hidden"]
            e["state"] = [*state, "hidden"]
    return elements


# -- the interface ---------------------------------------------------------------
PERFORM_ACTIONS = ("press", "set_value", "expand", "select", "focus")
INPUT_KINDS = ("click", "type", "keys", "key", "clipboard", "pointer")
# Freefall parity: input("pointer", what=...) for the engine's Drive mode (src-tauri shell_socket::pointer_input)
POINTER_WHATS = ("click", "drag", "move", "scroll")
POINTER_BUTTONS = ("left", "right", "middle")
POINTER_MODS = ("shift", "ctrl", "alt", "cmd")
POINTER_SCROLL_MAX = 20
POINTER_MAX_CLICKS = 3
KEYS = ("space", "return", "tab")  # the only keys input("key") sends (phase 5's keyboard way)
# PR B (uix/own-browser): input("browser", what="key") has its own list (src-tauri shell_socket::BROWSER_KEYS)
PUNCTUATION = tuple("[]=-/\\;',.`")
BROWSER_KEYS = ("enter", "tab", "space", "escape", "backspace", "up", "down", "left", "right", "pageup", "pagedown",
                "home", "end", "forwarddelete") + tuple("abcdefghijklmnopqrstuvwxyz0123456789") \
    + ("mediaplaypause", "medianext", "mediaprev", "volumeup", "volumedown", "volumemute") \
    + PUNCTUATION + tuple(f"f{n}" for n in range(1, 13))
BROWSER_SCROLL_MAX = 10
# Bug 106 (Chetan, 25 Dec 2026: "shouldn't it press anything the planner asks?"): any combination of real keys, by rule
# and not by a list; only users_own is never pressed. shell_socket::is_combo is the same rule (a test runs both).
COMBO_MODS = ("cmd", "ctrl", "alt", "shift")  # the order a combination is written in
COMBO_BASES = frozenset(k for k in BROWSER_KEYS if not k.startswith(("media", "volume")) and k != "backspace") | {"delete"}


def combo_parts(name: str) -> tuple | None:
    """(modifiers, key) of a combination written the one way both sides read it ("cmd+shift+t"), else None."""
    *mods, base = str(name or "").split("+")
    if not mods or base not in COMBO_BASES or mods != [m for m in COMBO_MODS if m in mods]:
        return None
    return frozenset(mods), base


def users_own(name: str) -> bool:
    """Force quit, log out, lock, and Windows' security screen: the user's to press, never Oculiz's."""
    mods, base = combo_parts(name) or (frozenset(), "")
    return (base == "q" and "cmd" in mods and bool(mods & {"ctrl", "shift"})) \
        or (base == "escape" and {"cmd", "alt"} <= mods) \
        or (base in ("delete", "forwarddelete") and "alt" in mods and bool(mods & {"ctrl", "cmd"}))


def is_combo(name: str) -> bool:
    return combo_parts(name) is not None and not users_own(name)


WATCH_KINDS = ("window_opened", "focus_changed", "value_changed", "user_input")


@runtime_checkable
class Platform(Protocol):
    name: str

    def displays(self) -> list[Monitor]: ...
    def cursor(self) -> tuple[int, int]: ...
    def windows(self, area=None, point=None) -> Windows: ...
    def snapshot(self, window: dict, area, timeout: float = 0.9, keep_unnamed: bool = False) -> list[dict]: ...
    # full=True adds what teach mode records: aid, cls, editable, password (F34).
    def element_at(self, px: float, py: float, full: bool = False) -> dict | None: ...
    def hold_at(self, px: float, py: float) -> Held | None: ...  # the element at the point itself, kept
    def hold_focused(self) -> Held | None: ...  # the element with the cursor itself; info also has its "value"
    def value_on(self, held: Held) -> str | None: ...  # what a held element's box holds now (never a private field)
    def set_on(self, held: Held, text: str) -> bool: ...
    # Does what a click on it would, by an action it says it has: "focus" (a text box), "press", "confirm"; "" for none.
    # focus_only: only the cursor. Never on a private field or on Oculiz itself. menu: a right click's action instead:
    # "menu", "unsure" (no answer in time: it may be open) or "" (nothing was done).
    def act_on(self, held: Held, focus_only: bool = False, menu: bool = False) -> str: ...
    def value_of(self, element: dict) -> str | None: ...       # a field's value (undo, phase 4)
    def focused(self) -> dict | None: ...                      # the element with keyboard focus (phase 5)
    def read_clipboard(self) -> str | None: ...                # the clipboard's text (undo, phase 4)
    def front_folder(self) -> str | None: ...                  # the file manager's front folder (Files, phase 7)
    def front_selection(self) -> list[str]: ...                # its selected items, when it is in front (phase 8)
    def front_app(self) -> dict | None: ...                    # app, window title, focused role (Part B; front.py)
    def browser_page(self, window: dict, enable: bool = False) -> dict | None: ...  # PR B: a browser window's page
    def browser_focus(self, window: dict) -> dict | None: ...  # bug 12: only where the keyboard is in that page, or None
    def document_text(self, window: dict, cap: int = 12000) -> str: ...  # the window's page/document, all its text
    def show_window(self, window: dict) -> bool: ...           # F2: bring a window to the front (tab_reuse)
    # A window that isn't on the screen (other_spaces: another Space, minimised, hidden) brought onto it; True once it
    # is seen there. Only on a platform with other_spaces (the Mac).
    # def bring_back(self, window: dict) -> bool
    # The window of another app that is in the way of this one, over a point of it or over all of it, or None:
    # {app, title, level, floating, rect, hwnd, pid} (shared.cover_of). Read only.
    def covering(self, window: dict, point=None) -> dict | None: ...
    # Is this window still there, on the screen or not (minimised, hidden, on another Space)? False: it is gone for good.
    # None: it can't be told. Read only.
    def window_exists(self, window: dict) -> bool | None: ...
    # Enter (cancel: Escape) on the focused field of app `pid` by Accessibility: "ran", "unsupported", "gone", "unsure".
    def confirm_focused(self, pid: int, cancel: bool = False) -> str: ...
    # Has a floating window of another app something at this point of `window`? None: it can't be told. Only on a
    # platform whose windows(point=).under is found among ordinary windows (the Mac). Read only.
    # def floating_at(self, window: dict, point) -> bool | None
    # The element's "at": the point to act at (else its centre). "in_app": the app's pid, asked itself for what it has
    # there, whatever is over it; it acts only on this very element (the Mac).
    def perform(self, element: dict, action: str, value: str | None = None) -> bool: ...
    def input(self, kind: str, **args) -> bool: ...
    def click_receipt(self) -> dict | None: ...               # the shell's word on the last click, once; None: none
    def windows_of(self, pid: int) -> dict | None: ...        # the app's windows on the screen: number -> title
    def watch(self, kinds, callback: Callable[[dict], None]) -> Callable[[], None]: ...
    def capture(self, display: Monitor) -> Shot | None: ...
    def capture_area(self, rect): ...                          # a PIL picture of a small area, for a look at one spot
    def health(self) -> dict: ...
    def os_name(self) -> str: ...
    def open_url(self, url: str) -> None: ...
    def warm_up(self) -> None: ...
    # The overlay's edge (W1): what the overlay sends -> logical; events -> the overlay's space.
    def from_overlay(self, monitor: dict | None, cursor, clicked: dict | None = None): ...
    def to_overlay(self, ev: dict) -> dict: ...


class NoPlatform:
    """No screen access (Linux CI, or a missing dependency): every read is
    empty, every action refused. The companion still answers questions."""
    name = "none"

    def front_app(self) -> dict | None:
        return None  # Part B: no screen access, no front app

    def browser_page(self, window: dict, enable: bool = False) -> dict | None:
        return None  # PR B: no screen access, no browser page

    def browser_focus(self, window: dict) -> dict | None:
        return None  # bug 12: no quick read here; the caller reads the whole page (browser_page)

    def document_text(self, window: dict, cap: int = 12000) -> str:
        return ""  # no screen access

    def covering(self, window: dict, point=None) -> dict | None:
        return None

    def window_exists(self, window: dict) -> bool | None:
        return None

    def show_window(self, window: dict) -> bool:
        return False  # F2: no screen access

    def displays(self) -> list[Monitor]:
        return [Monitor(0, 0, 0, 1920, 1080, 1.0, True)]

    def cursor(self) -> tuple[int, int]:
        return (0, 0)

    def windows(self, area=None, point=None) -> Windows:
        return Windows(dict(EMPTY_WINDOW), [], [], self.displays())

    def snapshot(self, window, area, timeout=0.9, keep_unnamed=False) -> list[dict]:
        return []

    def element_at(self, px, py, full=False) -> dict | None:
        return None

    def hold_at(self, px, py) -> Held | None:
        return None

    def hold_focused(self) -> Held | None:
        return None

    def value_on(self, held) -> str | None:
        return None

    def set_on(self, held, text) -> bool:
        return False

    def act_on(self, held, focus_only=False, menu=False) -> str:
        return ""

    def perform(self, element, action, value=None) -> bool:
        raise NotAttempted("no platform")

    def confirm_focused(self, pid: int, cancel: bool = False) -> str:
        return "unsupported"  # Enter or Escape by Accessibility: the Mac only

    def value_of(self, element) -> str | None:
        return None

    def focused(self) -> dict | None:
        return None

    def read_clipboard(self) -> str | None:
        return None

    def front_folder(self) -> str | None:
        return None

    def front_selection(self) -> list[str]:
        return []

    def from_overlay(self, monitor, cursor, clicked=None):
        return monitor, cursor, clicked  # the overlay already speaks logical points here

    def to_overlay(self, ev: dict) -> dict:
        return ev

    def click_receipt(self) -> dict | None:
        return None

    def windows_of(self, pid) -> dict | None:
        return None

    def input(self, kind, **args) -> bool:
        if kind == "clipboard":
            return False
        raise NoShell("no platform")

    def watch(self, kinds, callback):
        return lambda: None

    def capture(self, display) -> Shot | None:
        return None

    def capture_area(self, rect):
        return None

    def health(self) -> dict:
        return {}

    def os_name(self) -> str:
        return ""

    def open_url(self, url: str) -> None:
        import webbrowser

        webbrowser.open(url)

    def warm_up(self) -> None:
        pass
