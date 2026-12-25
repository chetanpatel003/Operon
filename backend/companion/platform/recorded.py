"""Recorded OS sources: feed a recorded snapshot through a real backend's
own logic (MacPlatform's window parsing, front-window choice, conversion;
WinPlatform's DPI conversion), with no OS calls. Used by the conformance
suite, the replay tests and the F10/F12/F21 tests.

A snapshot holds processed windows in logical points; this turns them back
into what the OS reports (CGWindowList dicts on macOS; physical pixels from
Win32 and UI Automation on Windows), so the real code runs on them.
"""

from __future__ import annotations

import os

from ... import apps
from .base import Monitor, Shot, scaled_size

TYPE_BOX = (420, 64)  # Oculiz's type box, roughly


def _elements_by_call(snap: dict):
    calls: dict[str, int] = {}

    def get(hwnd) -> list[dict]:
        key = str(hwnd or 0)
        answers = (snap.get("elements") or {}).get(key) or [[]]
        i = calls.get(key, 0)
        calls[key] = i + 1
        return [dict(c) for c in answers[min(i, len(answers) - 1)]]

    return get


def _smallest_at(snap: dict, px: float, py: float) -> dict | None:
    best = None
    for answers in (snap.get("elements") or {}).values():
        for c in (answers[-1] if answers else []):
            x, y, w, h = c["rect"]
            if x <= px < x + w and y <= py < y + h and (best is None or w * h < best["rect"][2] * best["rect"][3]):
                best = c
    return {"rect": list(best["rect"]), "kind": best.get("kind", ""), "name": best.get("name", "")} if best else None


def detail_of(c: dict) -> dict:
    """What teach mode records about a control, from a recording (F34)."""
    return {"aid": c.get("aid", ""), "cls": c.get("cls", ""), "editable": c.get("kind") == "edit" or bool(c.get("editable")),
            "password": bool(c.get("password"))}


def _detail_at(snap: dict, px: float, py: float) -> dict | None:
    hit = _smallest_at(snap, px, py)
    if hit is None:
        return None
    for answers in (snap.get("elements") or {}).values():
        for c in (answers[-1] if answers else []):
            if list(c["rect"]) == hit["rect"] and c.get("name", "") == hit["name"]:
                return {**hit, **detail_of(c)}
    return hit


def _bundle_for(app: str) -> str:
    entry = apps.APPS.get(apps.for_mac(app))
    return sorted(entry[2])[0] if entry and entry[2] else ""


class RecordedMacSource:
    """What macOS would report for a recorded snapshot. `front_infos`: extra
    CGWindowList dicts in front of everything (another app, Oculiz's type
    box). When the recorded front window is Oculiz itself, its type box is
    put in front, as it was when the snapshot was taken (F21)."""

    def __init__(self, snap: dict, scale: float = 2.0, front_infos: list | None = None,
                 shot_b64: str = "") -> None:
        self.snap, self.scale, self.shot_b64 = snap, scale, shot_b64
        self.front_infos = list(front_infos or [])
        self.captures = 0
        self.clipboard: list[str] = []
        self.clipboard_before = ""    # what the clipboard held before any copy (a test sets it)
        self.opened: list[str] = []
        self._elements = _elements_by_call(snap)

    @staticmethod
    def info(app: str, pid: int, hwnd: int, rect, title: str = "", layer: int = 0) -> dict:
        x, y, w, h = rect
        return {"kCGWindowOwnerName": app, "kCGWindowOwnerPID": pid, "kCGWindowNumber": hwnd,
                "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h}, "kCGWindowName": title,
                "kCGWindowLayer": layer, "kCGWindowAlpha": 1.0, "kCGWindowIsOnscreen": True}

    def window_infos(self, on_screen_only: bool = True) -> list:
        s = self.snap
        out = list(self.front_infos)
        front = s.get("window") or {}
        if (front.get("app") or "").lower() == "oculiz":
            cx, cy = s.get("cursor") or (100, 100)
            out.append(self.info("Oculiz", int(front.get("pid") or 99999), 1, [cx, cy, *TYPE_BOX], "Oculiz"))
        seen: set = set()
        if s.get("all_windows"):  # recorded with every display (F17/F18): z-order as it was
            for w in s["all_windows"]:
                if w.get("hwnd") and w.get("rect") and w["hwnd"] not in seen:
                    seen.add(w["hwnd"])
                    out.append(self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"],
                                         w.get("title", ""), layer=101 if w.get("popup") else 0))
        for w in s.get("popup_windows") or []:
            if w["hwnd"] in seen:
                continue
            out.append(self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"],
                                 w.get("title", ""), layer=101))
            seen.add(w["hwnd"])
        for w in [*(s.get("app_windows") or []), s.get("under"), front]:
            if w and w.get("hwnd") and w.get("rect") and w["hwnd"] not in seen:
                seen.add(w["hwnd"])
                out.append(self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"],
                                     w.get("title", "")))
        if not on_screen_only:
            for w in s.get("off_screen") or []:
                if w.get("hwnd") and w.get("rect"):
                    i = self.info(w.get("app") or "", int(w.get("pid") or 0), int(w["hwnd"]), w["rect"], w.get("title", ""))
                    i["kCGWindowIsOnscreen"] = False
                    out.append(i)
        return out

    def own_pids(self) -> set[int]:
        return {os.getpid()}

    def bundle_id(self, pid: int) -> str:
        for i in self.window_infos():
            if int(i["kCGWindowOwnerPID"]) == pid:
                return _bundle_for(i["kCGWindowOwnerName"])
        return ""

    def workspace_front(self) -> tuple[int, str]:
        w = self.snap.get("window") or {}  # what NSWorkspace said when recorded (stale: F10)
        return int(w.get("pid") or 0), str(w.get("app") or "")

    def focused_window_rect(self, pid: int):
        """PR F: a recording's AXFocusedWindow bounds when it has them (snap["focused_window"]), else None."""
        fw = self.snap.get("focused_window") or {}
        return list(fw["rect"]) if fw.get("rect") and int(fw.get("pid") or 0) == pid else None

    def monitors(self) -> list[Monitor]:
        mons = self.snap.get("monitors") or [self.snap["monitor"]]
        return [Monitor.from_dict({**m, "index": i, "scale": self.scale}) for i, m in enumerate(mons)]

    def cursor(self) -> tuple[int, int]:
        c = self.snap.get("cursor") or (0, 0)
        return int(c[0]), int(c[1])

    def elements(self, window: dict, area, timeout: float, keep_unnamed: bool) -> list[dict]:
        return self._elements(window.get("hwnd"))

    def clickable_at(self, px: float, py: float) -> dict | None:
        return _smallest_at(self.snap, px, py)

    def element_detail(self, px: float, py: float) -> dict | None:
        return _detail_at(self.snap, px, py)

    def value_at(self, px: float, py: float):
        return None

    def set_value_at(self, px: float, py: float, value: str) -> bool:
        return _smallest_at(self.snap, px, py) is not None

    def focused(self) -> dict | None:
        """Recordings hold no focus; a test may set snap["focused"] (logical points)."""
        f = self.snap.get("focused")
        return dict(f) if f else None

    def hold_focused(self):
        f = self.focused()
        return (dict(f, value=None), None) if f else None

    def value_on(self, el):
        return None

    def set_on(self, el, text: str) -> bool:
        return False

    def hold_at(self, px: float, py: float):
        got = self.element_detail(px, py)
        return (got, None) if got else None

    def act_on(self, el, focus_only: bool = False, menu: bool = False) -> str:
        return ""

    def has_at(self, pid: int, px: float, py: float):
        return True  # a recorded window is all there

    def act_in(self, pid: int, px: float, py: float, what: str, want: dict, value: str = "") -> str:
        return "unsupported"

    def in_selection(self, px: float, py: float) -> bool:
        return False  # a recording doesn't say what text is selected

    def press_at(self, px: float, py: float) -> str:
        return "unsupported"  # replay tests click (way 2); escalation tests use FakePlatform

    def focus_at(self, px: float, py: float) -> str:
        return "unsupported"

    def grab_area(self, rect):
        return None  # recordings keep no picture

    def grab(self, monitor: Monitor) -> Shot | None:
        """A Retina capture: the image is monitor size x scale in pixels, then scaled for the model."""
        self.captures += 1
        sh = self.snap.get("shot") or {}
        if sh.get("w") and sh.get("h"):
            w, h = sh["w"], sh["h"]
        else:
            w, h = scaled_size(round(monitor.w * monitor.scale), round(monitor.h * monitor.scale))
        return Shot(b64=self.shot_b64, w=w, h=h, monitor=monitor)

    def set_clipboard(self, text: str) -> bool:
        self.clipboard.append(text)
        return True

    def get_clipboard(self) -> str | None:
        return self.clipboard[-1] if self.clipboard else self.clipboard_before

    def permissions(self) -> dict:
        return {"accessibility": True, "screen_recording": True}

    def open_url(self, url: str) -> None:
        self.opened.append(url)

    def warm_up(self) -> None:
        pass


class RecordedWinSource:
    """What Windows would report for a recorded snapshot: physical pixels at
    each display's DPI scale (`scale` overrides every display's, for the
    conformance suite's 1x / 1.5x / 2x runs). Each display keeps its origin;
    sizes and offsets inside it are multiplied by its scale (W1)."""

    def __init__(self, snap: dict, scale: float | None = None, shot_b64: str = "") -> None:
        self.snap, self.shot_b64 = snap, shot_b64
        mons = snap.get("monitors") or [snap["monitor"]]
        self._log = [Monitor.from_dict({**m, "index": i, "scale": scale or m.get("scale") or 1.0})
                     for i, m in enumerate(mons)]
        self.captures = 0
        self.clipboard: list[str] = []
        self.clipboard_before = ""    # what the clipboard held before any copy (a test sets it)
        self.opened: list[str] = []
        self._elements = _elements_by_call(snap)

    # logical (recorded) <-> physical (what Win32 says)
    def _mon_log(self, x: float, y: float) -> Monitor:
        from .base import monitor_at

        return monitor_at(x, y, self._log) or self._log[0]

    def _mon_phys(self, px: float, py: float) -> Monitor:
        from .base import monitor_at

        phys = self.monitors()
        m = monitor_at(px, py, phys) or phys[0]
        return self._log[m.index]

    def _pt_phys(self, x, y):
        m = self._mon_log(x, y)
        return m.x + (x - m.x) * m.scale, m.y + (y - m.y) * m.scale

    def _pt_log(self, px, py):
        m = self._mon_phys(px, py)
        return m.x + (px - m.x) / m.scale, m.y + (py - m.y) / m.scale

    def _rect_phys(self, r):
        if not r:
            return r
        x, y, w, h = r
        m = self._mon_log(x + w / 2, y + h / 2)
        s = m.scale
        return [round(m.x + (x - m.x) * s), round(m.y + (y - m.y) * s), round(w * s), round(h * s)]

    def _win(self, w: dict | None) -> dict:
        if not w:
            return {"title": "", "process": "", "rect": None, "hwnd": 0}
        out = dict(w)
        out["rect"] = self._rect_phys(out.get("rect"))
        return out

    def monitors(self) -> list[Monitor]:
        return [Monitor(m.index, m.x, m.y, round(m.w * m.scale), round(m.h * m.scale), m.scale, m.primary)
                for m in self._log]

    def cursor(self) -> tuple[int, int]:
        c = self.snap.get("cursor") or (0, 0)
        px, py = self._pt_phys(float(c[0]), float(c[1]))
        return round(px), round(py)

    def foreground(self) -> dict:
        return self._win(self.snap.get("window"))

    def window_at(self, px: float, py: float) -> dict:
        x, y = self._pt_log(px, py)
        for w in [self.snap.get("under"), *(self.snap.get("app_windows") or [])]:
            r = (w or {}).get("rect")
            if r and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]:
                return self._win(w)
        return self._win(None)

    def windows_above(self, hwnd: int) -> list[dict]:
        """snap["above"]: the windows a test puts over the others (logical points)."""
        return [dict(self._win(w), level=int(bool(w.get("floating"))), floating=bool(w.get("floating")))
                for w in (self.snap.get("above") or [])]

    def app_windows(self, area, limit: int) -> list[dict]:
        return [self._win(w) for w in (self.snap.get("app_windows") or [])][:limit]

    def popup_windows(self, area, limit: int) -> list[dict]:
        return [self._win(w) for w in (self.snap.get("popup_windows") or [])][:limit]

    def elements(self, window: dict, area, timeout: float, keep_unnamed: bool) -> list[dict]:
        return [dict(c, rect=self._rect_phys(c["rect"])) for c in self._elements(window.get("hwnd"))]

    def clickable_at(self, px: float, py: float) -> dict | None:
        hit = _smallest_at(self.snap, *self._pt_log(px, py))
        return dict(hit, rect=self._rect_phys(hit["rect"])) if hit else None

    def element_detail(self, px: float, py: float) -> dict | None:
        hit = _detail_at(self.snap, *self._pt_log(px, py))
        return dict(hit, rect=self._rect_phys(hit["rect"])) if hit else None

    def value_at(self, px: float, py: float):
        return None

    def set_value_at(self, px: float, py: float, value: str) -> bool:
        return _smallest_at(self.snap, *self._pt_log(px, py)) is not None

    def focused(self) -> dict | None:
        """Recordings hold no focus; a test may set snap["focused"] (logical points)."""
        f = self.snap.get("focused")
        return dict(f, rect=self._rect_phys(f["rect"])) if f and f.get("rect") else None

    def hold_focused(self):
        f = self.focused()
        return (dict(f, value=None), None) if f else None

    def value_on(self, el):
        return None

    def set_on(self, el, text: str) -> bool:
        return False

    def hold_at(self, px: float, py: float):
        got = self.element_detail(px, py)
        return (got, None) if got else None

    def act_on(self, el, focus_only: bool = False, menu: bool = False) -> str:
        return ""

    def press_at(self, px: float, py: float) -> str:
        return "unsupported"  # replay tests click (way 2); escalation tests use FakePlatform

    def focus_at(self, px: float, py: float) -> str:
        return "unsupported"

    def grab_area(self, rect):
        return None  # recordings keep no picture

    def grab(self, monitor: Monitor) -> Shot | None:
        """A capture of the physical display, scaled for the model."""
        self.captures += 1
        sh = self.snap.get("shot") or {}
        w, h = (sh["w"], sh["h"]) if sh.get("w") and sh.get("h") else scaled_size(monitor.w, monitor.h)
        return Shot(b64=self.shot_b64, w=w, h=h, monitor=monitor)

    def set_clipboard(self, text: str) -> bool:
        self.clipboard.append(text)
        return True

    def get_clipboard(self) -> str | None:
        return self.clipboard[-1] if self.clipboard else self.clipboard_before

    def permissions(self) -> dict:
        return {"accessibility": True, "screen_recording": True}

    def open_url(self, url: str) -> None:
        self.opened.append(url)

    def warm_up(self) -> None:
        pass
